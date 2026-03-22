# bank_provider/main.py
# This file is used for Banks A, B, and C
# Configure BANK_NAME environment variable to differentiate between banks

from fastapi import FastAPI, HTTPException, Header, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Optional, Dict
from datetime import datetime, timedelta
import httpx
import logging
import os
import random

# Configure logging
BANK_NAME = os.getenv("BANK_NAME", "BANK_A")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(f'{BANK_NAME.lower()}.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=f"{BANK_NAME} Financial Data Provider API",
    description=f"Financial data provider service for {BANK_NAME}",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configuration
CONSENT_MANAGER_URL = os.getenv("CONSENT_MANAGER_URL", "http://localhost:8000")
API_KEY = os.getenv(f"{BANK_NAME}_API_KEY", f"{BANK_NAME.lower()}-secret-key")

# ============= MODELS =============

class FinancialDataRequest(BaseModel):
    user_id: str = Field(..., description="User identifier")
    consent_id: str = Field(..., description="Consent ID from Consent Manager")
    data_types: List[str] = Field(..., description="Types of data requested")
    requesting_bank: str = Field(..., description="Bank requesting the data")

    class Config:
        schema_extra = {
            "example": {
                "user_id": "user123",
                "consent_id": "consent_abc123xyz",
                "data_types": ["balance", "transactions"],
                "requesting_bank": "BANK_D"
            }
        }

class Transaction(BaseModel):
    transaction_id: str
    date: str
    amount: float
    description: str
    category: str
    balance_after: float

class AccountBalance(BaseModel):
    account_number: str
    account_type: str
    current_balance: float
    available_balance: float
    currency: str

class Statement(BaseModel):
    statement_period: str
    opening_balance: float
    closing_balance: float
    total_credits: float
    total_debits: float
    average_balance: float
    minimum_balance: float

class FinancialDataResponse(BaseModel):
    bank: str
    user_id: str
    data: Dict
    timestamp: datetime
    consent_id: str

# ============= MOCK DATABASE =============
# In production, this would be a real database

def generate_mock_transactions(user_id: str, count: int = 10) -> List[Transaction]:
    """Generate mock transaction data"""
    transactions = []
    balance = 50000.00
    categories = ["Salary", "Groceries", "Utilities", "Entertainment", "Transport", "Healthcare", "Shopping"]
    
    for i in range(count):
        days_ago = count - i
        amount = random.uniform(-500, 5000) if i % 3 == 0 else random.uniform(-200, -50)
        balance += amount
        
        transactions.append(Transaction(
            transaction_id=f"TXN_{BANK_NAME}_{i:04d}",
            date=(datetime.utcnow() - timedelta(days=days_ago)).strftime("%Y-%m-%d"),
            amount=round(amount, 2),
            description=random.choice(categories),
            category=random.choice(categories),
            balance_after=round(balance, 2)
        ))
    
    return sorted(transactions, key=lambda x: x.date, reverse=True)

def get_user_financial_data(user_id: str) -> Dict:
    """Get mock financial data for a user"""
    transactions = generate_mock_transactions(user_id, 15)
    current_balance = transactions[0].balance_after if transactions else 50000.00
    
    return {
        "balance": AccountBalance(
            account_number=f"{BANK_NAME}_{user_id}_001",
            account_type="Savings",
            current_balance=current_balance,
            available_balance=current_balance - 1000.00,  # Minimum balance hold
            currency="USD"
        ).dict(),
        "transactions": [t.dict() for t in transactions],
        "statements": Statement(
            statement_period="2026-01",
            opening_balance=45000.00,
            closing_balance=current_balance,
            total_credits=sum(t.amount for t in transactions if t.amount > 0),
            total_debits=abs(sum(t.amount for t in transactions if t.amount < 0)),
            average_balance=(45000.00 + current_balance) / 2,
            minimum_balance=min(t.balance_after for t in transactions)
        ).dict()
    }

# In-memory user database
USER_DATABASE = {}

def initialize_user_data():
    """Initialize some mock users"""
    for user_id in ["user123", "user456", "user789"]:
        USER_DATABASE[user_id] = get_user_financial_data(user_id)

initialize_user_data()

# ============= HELPER FUNCTIONS =============

async def verify_consent_with_manager(
    consent_id: str,
    requesting_bank: str,
    user_id: str
) -> Dict:
    """Verify consent with Consent Manager"""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{CONSENT_MANAGER_URL}/consent/verify",
                params={
                    "consent_id": consent_id,
                    "requesting_bank": requesting_bank,
                    "data_source_bank": BANK_NAME
                }
            )
            
            if response.status_code != 200:
                logger.error(f"Consent verification failed: {response.status_code}")
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Consent verification failed"
                )
            
            consent_data = response.json()
            
            if not consent_data.get("valid", False):
                logger.warning(f"Invalid consent: {consent_id}")
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Invalid or expired consent"
                )
            
            # Verify user ID matches
            if consent_data.get("user_id") != user_id:
                logger.error(f"User ID mismatch: Expected {user_id}, got {consent_data.get('user_id')}")
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User ID mismatch in consent"
                )
            
            return consent_data
    
    except httpx.RequestError as e:
        logger.error(f"Error connecting to Consent Manager: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Consent Manager unavailable"
        )

# ============= ENDPOINTS =============

@app.get("/")
async def root():
    return {
        "bank": BANK_NAME,
        "service": "Financial Data Provider",
        "version": "1.0.0",
        "status": "running"
    }

@app.post("/api/financial-data", response_model=FinancialDataResponse)
async def get_financial_data(
    request: FinancialDataRequest,
    authorization: Optional[str] = Header(None)
):
    """
    Provide financial data after consent verification
    
    This endpoint is called by Bank D to fetch user's financial data
    """
    try:
        logger.info(f"Financial data request received for user: {request.user_id}")
        
        # Verify consent with Consent Manager
        consent_info = await verify_consent_with_manager(
            request.consent_id,
            request.requesting_bank,
            request.user_id
        )
        
        logger.info(f"Consent verified for user: {request.user_id}")
        
        # Check if user exists in this bank
        if request.user_id not in USER_DATABASE:
            logger.warning(f"User not found: {request.user_id}")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User {request.user_id} not found in {BANK_NAME}"
            )
        
        # Get user's financial data
        user_data = USER_DATABASE[request.user_id]
        
        # Filter data based on consent
        response_data = {}
        allowed_data_types = consent_info.get("data_types", [])
        
        for data_type in request.data_types:
            if data_type in allowed_data_types and data_type in user_data:
                response_data[data_type] = user_data[data_type]
            else:
                logger.warning(f"Data type {data_type} not authorized or not available")
        
        if not response_data:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No authorized data types available"
            )
        
        logger.info(f"Financial data sent for user: {request.user_id} - Data types: {list(response_data.keys())}")
        
        return FinancialDataResponse(
            bank=BANK_NAME,
            user_id=request.user_id,
            data=response_data,
            timestamp=datetime.utcnow(),
            consent_id=request.consent_id
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing financial data request: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process request: {str(e)}"
        )

@app.post("/api/users/{user_id}/register")
async def register_user(user_id: str):
    """
    Register a new user in the bank
    For testing purposes
    """
    try:
        if user_id in USER_DATABASE:
            return {
                "message": "User already exists",
                "user_id": user_id,
                "bank": BANK_NAME
            }
        
        USER_DATABASE[user_id] = get_user_financial_data(user_id)
        
        logger.info(f"New user registered: {user_id}")
        
        return {
            "message": "User registered successfully",
            "user_id": user_id,
            "bank": BANK_NAME,
            "account_number": USER_DATABASE[user_id]["balance"]["account_number"]
        }
    
    except Exception as e:
        logger.error(f"Error registering user: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to register user: {str(e)}"
        )

@app.get("/api/users")
async def list_users():
    """List all registered users (for testing)"""
    return {
        "bank": BANK_NAME,
        "total_users": len(USER_DATABASE),
        "users": list(USER_DATABASE.keys())
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "bank": BANK_NAME,
        "timestamp": datetime.utcnow(),
        "total_users": len(USER_DATABASE),
        "consent_manager_url": CONSENT_MANAGER_URL
    }

# ============= RUN SERVER =============

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("BANK_PORT", 8001))
    
    logger.info(f"Starting {BANK_NAME} on port {port}")
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info"
    )
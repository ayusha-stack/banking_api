# bank_loan_requester/main.py
# Bank D - Loan requesting bank that aggregates data from other banks

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Dict, Optional
from datetime import datetime
import httpx
import logging
import os
from enum import Enum

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('bank_d_loan_requester.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Bank D - Loan Application System",
    description="Loan application system with multi-bank financial data aggregation",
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
BANK_NAME = "BANK_D"
CONSENT_MANAGER_URL = os.getenv("CONSENT_MANAGER_URL", "http://localhost:8000")
DATA_PROVIDER_BANKS = {
    "BANK_A": os.getenv("BANK_A_URL", "http://localhost:8001"),
    "BANK_B": os.getenv("BANK_B_URL", "http://localhost:8002"),
    "BANK_C": os.getenv("BANK_C_URL", "http://localhost:8003")
}

# ============= MODELS =============

class LoanStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    PROCESSING = "processing"

class LoanApplication(BaseModel):
    user_id: str = Field(..., description="User ID applying for loan")
    loan_amount: float = Field(..., ge=1000, le=1000000, description="Loan amount requested")
    loan_purpose: str = Field(..., description="Purpose of loan")
    other_banks: List[str] = Field(..., description="Banks where user has accounts")
    
    class Config:
        schema_extra = {
            "example": {
                "user_id": "user123",
                "loan_amount": 100000.00,
                "loan_purpose": "Home renovation",
                "other_banks": ["BANK_A", "BANK_B", "BANK_C"]
            }
        }

class LoanApplicationResponse(BaseModel):
    application_id: str
    message: str
    consent_id: str
    consent_token: str
    next_step: str

class AggregatedFinancialData(BaseModel):
    user_id: str
    banks_data: Dict
    total_balance: float
    total_transactions: int
    credit_score: float
    aggregation_timestamp: datetime

class LoanDecision(BaseModel):
    application_id: str
    approved: bool
    loan_amount: float
    interest_rate: Optional[float] = None
    tenure_months: Optional[int] = None
    monthly_emi: Optional[float] = None
    message: str
    credit_score: float
    decision_timestamp: datetime

# ============= IN-MEMORY STORAGE =============

loan_applications = {}
financial_data_cache = {}

# ============= HELPER FUNCTIONS =============

async def create_consent(user_id: str, other_banks: List[str]) -> Dict:
    """Create consent via Consent Manager"""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{CONSENT_MANAGER_URL}/consent/create",
                json={
                    "user_id": user_id,
                    "requesting_bank": BANK_NAME,
                    "data_sources": other_banks,
                    "purpose": "loan_application",
                    "data_types": ["balance", "transactions", "statements"],
                    "validity_days": 30
                }
            )
            
            if response.status_code != 201:
                logger.error(f"Failed to create consent: {response.status_code}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to create consent"
                )
            
            return response.json()
    
    except httpx.RequestError as e:
        logger.error(f"Error connecting to Consent Manager: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Consent Manager unavailable"
        )

async def fetch_bank_data(
    bank_name: str,
    bank_url: str,
    user_id: str,
    consent_id: str
) -> Dict:
    """Fetch financial data from a specific bank"""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{bank_url}/api/financial-data",
                json={
                    "user_id": user_id,
                    "consent_id": consent_id,
                    "data_types": ["balance", "transactions", "statements"],
                    "requesting_bank": BANK_NAME
                }
            )
            
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 404:
                logger.warning(f"User not found in {bank_name}")
                return {"error": "user_not_found", "bank": bank_name}
            else:
                logger.error(f"Error fetching data from {bank_name}: {response.status_code}")
                return {"error": "fetch_failed", "bank": bank_name}
    
    except httpx.RequestError as e:
        logger.error(f"Error connecting to {bank_name}: {str(e)}")
        return {"error": "connection_failed", "bank": bank_name}

def calculate_credit_score(aggregated_data: Dict) -> float:
    """
    Calculate credit score based on aggregated financial data
    
    Scoring factors:
    - Total balance (40%)
    - Transaction history (30%)
    - Average balance from statements (20%)
    - Number of active accounts (10%)
    """
    try:
        total_balance = aggregated_data["total_balance"]
        total_transactions = aggregated_data["total_transactions"]
        num_banks = len([b for b in aggregated_data["banks_data"].values() if "error" not in b])
        
        # Calculate average balance from statements
        avg_balances = []
        for bank_data in aggregated_data["banks_data"].values():
            if "error" not in bank_data and "data" in bank_data:
                if "statements" in bank_data["data"]:
                    avg_balances.append(bank_data["data"]["statements"]["average_balance"])
        
        avg_balance = sum(avg_balances) / len(avg_balances) if avg_balances else 0
        
        # Scoring formula (0-100)
        balance_score = min(40, (total_balance / 10000) * 4)  # 40% weight
        transaction_score = min(30, (total_transactions / 10) * 3)  # 30% weight
        avg_balance_score = min(20, (avg_balance / 10000) * 2)  # 20% weight
        account_score = min(10, num_banks * 3.33)  # 10% weight
        
        final_score = balance_score + transaction_score + avg_balance_score + account_score
        
        return round(final_score, 2)
    
    except Exception as e:
        logger.error(f"Error calculating credit score: {str(e)}")
        return 0.0

def calculate_loan_terms(loan_amount: float, credit_score: float) -> Dict:
    """Calculate loan terms based on credit score"""
    
    if credit_score >= 80:
        interest_rate = 7.5
        tenure_months = 60
    elif credit_score >= 60:
        interest_rate = 9.5
        tenure_months = 48
    elif credit_score >= 40:
        interest_rate = 12.0
        tenure_months = 36
    else:
        return None  # Loan rejected
    
    # Calculate EMI using reducing balance method
    monthly_rate = interest_rate / (12 * 100)
    monthly_emi = (loan_amount * monthly_rate * (1 + monthly_rate) ** tenure_months) / \
                  ((1 + monthly_rate) ** tenure_months - 1)
    
    return {
        "interest_rate": interest_rate,
        "tenure_months": tenure_months,
        "monthly_emi": round(monthly_emi, 2)
    }

# ============= ENDPOINTS =============

@app.get("/")
async def root():
    return {
        "bank": BANK_NAME,
        "service": "Loan Application System",
        "version": "1.0.0",
        "status": "running"
    }

@app.post("/loan/apply", response_model=LoanApplicationResponse)
async def apply_loan(loan_app: LoanApplication):
    """
    Step 1: User applies for loan
    
    This initiates the consent flow with Consent Manager
    """
    try:
        logger.info(f"Loan application received from user: {loan_app.user_id}")
        
        # Generate application ID
        import secrets
        application_id = f"LOAN_{BANK_NAME}_{secrets.token_urlsafe(16)}"
        
        # Create consent via Consent Manager
        consent_data = await create_consent(loan_app.user_id, loan_app.other_banks)
        
        # Store loan application
        loan_applications[application_id] = {
            "application_id": application_id,
            "user_id": loan_app.user_id,
            "loan_amount": loan_app.loan_amount,
            "loan_purpose": loan_app.loan_purpose,
            "other_banks": loan_app.other_banks,
            "consent_id": consent_data["consent_id"],
            "consent_token": consent_data["access_token"],
            "status": LoanStatus.PENDING,
            "created_at": datetime.utcnow()
        }
        
        logger.info(f"Loan application created: {application_id}")
        
        return LoanApplicationResponse(
            application_id=application_id,
            message="Loan application initiated successfully",
            consent_id=consent_data["consent_id"],
            consent_token=consent_data["access_token"],
            next_step="User must approve consent in Consent Manager"
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing loan application: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process loan application: {str(e)}"
        )

@app.post("/loan/fetch-financial-data", response_model=AggregatedFinancialData)
async def fetch_financial_data(application_id: str):
    """
    Step 2: Fetch financial data from all banks
    
    After user approves consent, Bank D fetches data from Banks A, B, C
    """
    try:
        # Get loan application
        if application_id not in loan_applications:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Loan application not found"
            )
        
        loan_app = loan_applications[application_id]
        user_id = loan_app["user_id"]
        consent_id = loan_app["consent_id"]
        
        logger.info(f"Fetching financial data for application: {application_id}")
        
        # Update status
        loan_app["status"] = LoanStatus.PROCESSING
        
        # Aggregate data from all banks
        aggregated_data = {
            "user_id": user_id,
            "banks_data": {},
            "total_balance": 0.0,
            "total_transactions": 0,
            "aggregation_timestamp": datetime.utcnow()
        }
        
        # Fetch data from each bank in parallel
        import asyncio
        
        tasks = []
        for bank_name in loan_app["other_banks"]:
            if bank_name in DATA_PROVIDER_BANKS:
                bank_url = DATA_PROVIDER_BANKS[bank_name]
                tasks.append(fetch_bank_data(bank_name, bank_url, user_id, consent_id))
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Process results
        for i, bank_name in enumerate(loan_app["other_banks"]):
            if i < len(results):
                result = results[i]
                if isinstance(result, dict):
                    aggregated_data["banks_data"][bank_name] = result
                    
                    # Aggregate if successful
                    if "error" not in result and "data" in result:
                        # Sum balances
                        if "balance" in result["data"]:
                            aggregated_data["total_balance"] += result["data"]["balance"]["current_balance"]
                        
                        # Count transactions
                        if "transactions" in result["data"]:
                            aggregated_data["total_transactions"] += len(result["data"]["transactions"])
        
        # Calculate credit score
        credit_score = calculate_credit_score(aggregated_data)
        aggregated_data["credit_score"] = credit_score
        
        # Cache financial data
        financial_data_cache[application_id] = aggregated_data
        
        logger.info(f"Financial data aggregated for application: {application_id} - Credit Score: {credit_score}")
        
        return AggregatedFinancialData(**aggregated_data)
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching financial data: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch financial data: {str(e)}"
        )

@app.post("/loan/process", response_model=LoanDecision)
async def process_loan(application_id: str):
    """
    Step 3: Process loan application and make decision
    
    Analyzes aggregated financial data and approves/rejects loan
    """
    try:
        # Get loan application
        if application_id not in loan_applications:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Loan application not found"
            )
        
        loan_app = loan_applications[application_id]
        
        # Check if financial data is available
        if application_id not in financial_data_cache:
            # Fetch financial data first
            await fetch_financial_data(application_id)
        
        financial_data = financial_data_cache[application_id]
        credit_score = financial_data["credit_score"]
        loan_amount = loan_app["loan_amount"]
        
        logger.info(f"Processing loan application: {application_id}")
        
        # Loan decision logic
        # Requirement: Credit score >= 40 and Total balance >= 20% of loan amount
        min_balance_required = loan_amount * 0.2
        
        if credit_score >= 40 and financial_data["total_balance"] >= min_balance_required:
            # Approved
            loan_terms = calculate_loan_terms(loan_amount, credit_score)
            
            loan_app["status"] = LoanStatus.APPROVED
            loan_app["decision_timestamp"] = datetime.utcnow()
            loan_app["credit_score"] = credit_score
            loan_app["loan_terms"] = loan_terms
            
            logger.info(f"Loan approved: {application_id}")
            
            return LoanDecision(
                application_id=application_id,
                approved=True,
                loan_amount=loan_amount,
                interest_rate=loan_terms["interest_rate"],
                tenure_months=loan_terms["tenure_months"],
                monthly_emi=loan_terms["monthly_emi"],
                message="Loan approved! Congratulations!",
                credit_score=credit_score,
                decision_timestamp=datetime.utcnow()
            )
        else:
            # Rejected
            loan_app["status"] = LoanStatus.REJECTED
            loan_app["decision_timestamp"] = datetime.utcnow()
            loan_app["credit_score"] = credit_score
            
            reason = []
            if credit_score < 40:
                reason.append(f"Low credit score ({credit_score})")
            if financial_data["total_balance"] < min_balance_required:
                reason.append(f"Insufficient balance (Required: ${min_balance_required:.2f}, Available: ${financial_data['total_balance']:.2f})")
            
            logger.info(f"Loan rejected: {application_id} - Reasons: {', '.join(reason)}")
            
            return LoanDecision(
                application_id=application_id,
                approved=False,
                loan_amount=loan_amount,
                message=f"Loan application rejected. Reasons: {', '.join(reason)}",
                credit_score=credit_score,
                decision_timestamp=datetime.utcnow()
            )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing loan: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process loan: {str(e)}"
        )

@app.get("/loan/status/{application_id}")
async def get_loan_status(application_id: str):
    """Get loan application status"""
    try:
        if application_id not in loan_applications:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Loan application not found"
            )
        
        loan_app = loan_applications[application_id]
        
        return {
            "application_id": application_id,
            "user_id": loan_app["user_id"],
            "loan_amount": loan_app["loan_amount"],
            "status": loan_app["status"],
            "created_at": loan_app["created_at"],
            "credit_score": loan_app.get("credit_score"),
            "loan_terms": loan_app.get("loan_terms")
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching loan status: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch loan status: {str(e)}"
        )

@app.get("/loan/applications")
async def list_applications():
    """List all loan applications"""
    return {
        "total_applications": len(loan_applications),
        "applications": [
            {
                "application_id": app_id,
                "user_id": app["user_id"],
                "loan_amount": app["loan_amount"],
                "status": app["status"],
                "created_at": app["created_at"]
            }
            for app_id, app in loan_applications.items()
        ]
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "bank": BANK_NAME,
        "timestamp": datetime.utcnow(),
        "total_applications": len(loan_applications),
        "consent_manager_url": CONSENT_MANAGER_URL,
        "connected_banks": list(DATA_PROVIDER_BANKS.keys())
    }

# ============= RUN SERVER =============

if __name__ == "__main__":
    import uvicorn
    
    logger.info(f"Starting {BANK_NAME} Loan Application System")
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8004,
        log_level="info"
    )
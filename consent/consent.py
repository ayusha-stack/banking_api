# consent_manager/main.py
from fastapi import FastAPI, HTTPException, Depends, status
from fastapi.security import OAuth2AuthorizationCodeBearer
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime, timedelta
import jwt
import secrets
import logging
from enum import Enum

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('consent_manager.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Consent Manager API",
    description="Central consent management platform for multi-bank data sharing",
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
SECRET_KEY = "your-super-secret-key-change-in-production-use-env-variable"
ALGORITHM = "HS256"

# OAuth2 scheme
oauth2_scheme = OAuth2AuthorizationCodeBearer(
    authorizationUrl="/oauth/authorize",
    tokenUrl="/oauth/token"
)

# ============= MODELS =============

class ConsentStatus(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"

class DataType(str, Enum):
    BALANCE = "balance"
    TRANSACTIONS = "transactions"
    STATEMENTS = "statements"
    CREDIT_SCORE = "credit_score"

class ConsentRequest(BaseModel):
    user_id: str = Field(..., description="Unique user identifier")
    requesting_bank: str = Field(..., description="Bank requesting data (e.g., BANK_D)")
    data_sources: List[str] = Field(..., description="Banks to fetch data from (e.g., [BANK_A, BANK_B])")
    purpose: str = Field(..., description="Purpose of data access (e.g., loan_application)")
    data_types: List[str] = Field(..., description="Types of data requested")
    validity_days: int = Field(default=30, ge=1, le=365, description="Consent validity in days")

    class Config:
        schema_extra = {
            "example": {
                "user_id": "user123",
                "requesting_bank": "BANK_D",
                "data_sources": ["BANK_A", "BANK_B", "BANK_C"],
                "purpose": "loan_application",
                "data_types": ["balance", "transactions", "statements"],
                "validity_days": 30
            }
        }

class ConsentResponse(BaseModel):
    consent_id: str
    access_token: str
    expires_at: datetime
    message: str

class ConsentVerificationResponse(BaseModel):
    valid: bool
    user_id: Optional[str] = None
    data_types: Optional[List[str]] = None
    purpose: Optional[str] = None
    requesting_bank: Optional[str] = None

class ConsentRevokeRequest(BaseModel):
    consent_id: str
    user_id: str

class ConsentListResponse(BaseModel):
    consent_id: str
    user_id: str
    requesting_bank: str
    data_sources: List[str]
    status: str
    created_at: datetime
    expires_at: datetime

# ============= DATABASE (In-Memory) =============
# In production, use PostgreSQL/MySQL

consent_store = {}
audit_log = []

def log_audit(action: str, user_id: str, consent_id: str, details: dict):
    """Log all consent-related actions for audit trail"""
    audit_entry = {
        "timestamp": datetime.utcnow(),
        "action": action,
        "user_id": user_id,
        "consent_id": consent_id,
        "details": details
    }
    audit_log.append(audit_entry)
    logger.info(f"AUDIT: {action} - User: {user_id} - Consent: {consent_id}")

# ============= ENDPOINTS =============

@app.get("/")
async def root():
    return {
        "service": "Consent Manager",
        "version": "1.0.0",
        "status": "running"
    }

@app.post("/consent/create", response_model=ConsentResponse, status_code=status.HTTP_201_CREATED)
async def create_consent(consent_req: ConsentRequest):
    """
    Create a new consent for data sharing
    
    User authorizes Bank D to access their data from Banks A, B, C
    """
    try:
        # Generate unique consent ID
        consent_id = f"consent_{secrets.token_urlsafe(32)}"
        
        # Calculate expiry
        expires_at = datetime.utcnow() + timedelta(days=consent_req.validity_days)
        
        # Create JWT payload
        consent_payload = {
            "consent_id": consent_id,
            "user_id": consent_req.user_id,
            "requesting_bank": consent_req.requesting_bank,
            "data_sources": consent_req.data_sources,
            "data_types": consent_req.data_types,
            "purpose": consent_req.purpose,
            "exp": expires_at,
            "iat": datetime.utcnow()
        }
        
        # Generate JWT token
        access_token = jwt.encode(consent_payload, SECRET_KEY, algorithm=ALGORITHM)
        
        # Store consent
        consent_store[consent_id] = {
            "consent_request": consent_req.dict(),
            "access_token": access_token,
            "created_at": datetime.utcnow(),
            "expires_at": expires_at,
            "status": ConsentStatus.ACTIVE
        }
        
        # Audit log
        log_audit(
            action="CONSENT_CREATED",
            user_id=consent_req.user_id,
            consent_id=consent_id,
            details={"requesting_bank": consent_req.requesting_bank, "data_sources": consent_req.data_sources}
        )
        
        logger.info(f"Consent created: {consent_id} for user {consent_req.user_id}")
        
        return ConsentResponse(
            consent_id=consent_id,
            access_token=access_token,
            expires_at=expires_at,
            message="Consent created successfully"
        )
    
    except Exception as e:
        logger.error(f"Error creating consent: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create consent: {str(e)}"
        )

@app.post("/consent/verify", response_model=ConsentVerificationResponse)
async def verify_consent(
    consent_id: str,
    requesting_bank: str,
    data_source_bank: str
):
    """
    Verify if a consent is valid for data access
    
    Called by Banks A, B, C to verify if Bank D has valid consent
    """
    try:
        # Check if consent exists
        if consent_id not in consent_store:
            logger.warning(f"Consent not found: {consent_id}")
            return ConsentVerificationResponse(
                valid=False,
                user_id=None,
                data_types=None,
                purpose=None
            )
        
        consent = consent_store[consent_id]
        
        # Check if revoked
        if consent["status"] == ConsentStatus.REVOKED:
            logger.warning(f"Consent revoked: {consent_id}")
            return ConsentVerificationResponse(valid=False)
        
        # Verify JWT token
        try:
            token_data = jwt.decode(
                consent["access_token"],
                SECRET_KEY,
                algorithms=[ALGORITHM]
            )
        except jwt.ExpiredSignatureError:
            logger.warning(f"Consent expired: {consent_id}")
            consent["status"] = ConsentStatus.EXPIRED
            return ConsentVerificationResponse(valid=False)
        except jwt.InvalidTokenError as e:
            logger.error(f"Invalid consent token: {consent_id} - {str(e)}")
            return ConsentVerificationResponse(valid=False)
        
        # Verify requesting bank matches
        if token_data["requesting_bank"] != requesting_bank:
            logger.warning(f"Unauthorized requesting bank: {requesting_bank} for consent {consent_id}")
            return ConsentVerificationResponse(valid=False)
        
        # Verify data source bank is authorized
        if data_source_bank not in token_data["data_sources"]:
            logger.warning(f"Unauthorized data source: {data_source_bank} for consent {consent_id}")
            return ConsentVerificationResponse(valid=False)
        
        # Audit log
        log_audit(
            action="CONSENT_VERIFIED",
            user_id=token_data["user_id"],
            consent_id=consent_id,
            details={
                "requesting_bank": requesting_bank,
                "data_source_bank": data_source_bank,
                "verification_result": "valid"
            }
        )
        
        logger.info(f"Consent verified: {consent_id}")
        
        return ConsentVerificationResponse(
            valid=True,
            user_id=token_data["user_id"],
            data_types=token_data["data_types"],
            purpose=token_data["purpose"],
            requesting_bank=token_data["requesting_bank"]
        )
    
    except Exception as e:
        logger.error(f"Error verifying consent: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to verify consent: {str(e)}"
        )

@app.post("/consent/revoke")
async def revoke_consent(revoke_req: ConsentRevokeRequest):
    """
    Revoke a consent
    
    User can revoke consent at any time
    """
    try:
        consent_id = revoke_req.consent_id
        user_id = revoke_req.user_id
        
        # Check if consent exists
        if consent_id not in consent_store:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Consent not found"
            )
        
        consent = consent_store[consent_id]
        
        # Verify user owns this consent
        if consent["consent_request"]["user_id"] != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized: You don't own this consent"
            )
        
        # Revoke consent
        consent["status"] = ConsentStatus.REVOKED
        consent["revoked_at"] = datetime.utcnow()
        
        # Audit log
        log_audit(
            action="CONSENT_REVOKED",
            user_id=user_id,
            consent_id=consent_id,
            details={"revoked_by": "user"}
        )
        
        logger.info(f"Consent revoked: {consent_id} by user {user_id}")
        
        return {
            "message": "Consent revoked successfully",
            "consent_id": consent_id,
            "revoked_at": consent["revoked_at"]
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error revoking consent: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to revoke consent: {str(e)}"
        )

@app.get("/consent/list/{user_id}", response_model=List[ConsentListResponse])
async def list_user_consents(user_id: str):
    """
    List all consents for a user
    """
    try:
        user_consents = []
        
        for consent_id, consent_data in consent_store.items():
            if consent_data["consent_request"]["user_id"] == user_id:
                user_consents.append(
                    ConsentListResponse(
                        consent_id=consent_id,
                        user_id=user_id,
                        requesting_bank=consent_data["consent_request"]["requesting_bank"],
                        data_sources=consent_data["consent_request"]["data_sources"],
                        status=consent_data["status"],
                        created_at=consent_data["created_at"],
                        expires_at=consent_data["expires_at"]
                    )
                )
        
        return user_consents
    
    except Exception as e:
        logger.error(f"Error listing consents: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list consents: {str(e)}"
        )

@app.get("/audit/{consent_id}")
async def get_audit_trail(consent_id: str):
    """
    Get audit trail for a specific consent
    """
    try:
        consent_audit = [
            entry for entry in audit_log
            if entry["consent_id"] == consent_id
        ]
        
        return {
            "consent_id": consent_id,
            "audit_trail": consent_audit
        }
    
    except Exception as e:
        logger.error(f"Error fetching audit trail: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch audit trail: {str(e)}"
        )

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "Consent Manager",
        "timestamp": datetime.utcnow(),
        "total_consents": len(consent_store),
        "audit_entries": len(audit_log)
    }

# ============= RUN SERVER =============

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )
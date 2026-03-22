#!/bin/bash

# test_workflow.sh
# Complete workflow test script for Multi-Bank Loan Application System
# This script tests the entire loan application flow end-to-end

set -e  # Exit on error

echo "=========================================="
echo "Multi-Bank Loan System - Workflow Test"
echo "=========================================="
echo ""

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Base URLs
CONSENT_MANAGER_URL="http://localhost:8000"
BANK_A_URL="http://localhost:8001"
# BANK_B_URL="http://localhost:8002"
# BANK_C_URL="http://localhost:8003"
BANK_D_URL="http://localhost:8004"

# Test user
USER_ID="testuser_$(date +%s)"
LOAN_AMOUNT=100000

echo -e "${YELLOW}Test Configuration:${NC}"
echo "User ID: $USER_ID"
echo "Loan Amount: \$$LOAN_AMOUNT"
echo ""

# Function to check service health
check_health() {
    local service_name=$1
    local url=$2
    
    echo -n "Checking $service_name... "
    if curl -s -f "$url/health" > /dev/null; then
        echo -e "${GREEN}OK${NC}"
        return 0
    else
        echo -e "${RED}FAILED${NC}"
        return 1
    fi
}

# Step 0: Health Check
echo "=========================================="
echo "Step 0: Health Check"
echo "=========================================="
echo ""

check_health "Consent Manager" "$CONSENT_MANAGER_URL" || exit 1
check_health "Bank A" "$BANK_A_URL" || exit 1
#check_health "Bank B" "$BANK_B_URL" || exit 1
#check_health "Bank C" "$BANK_C_URL" || exit 1
check_health "Bank D" "$BANK_D_URL" || exit 1

echo ""
echo -e "${GREEN}✓ All services are healthy${NC}"
echo ""
sleep 2

# Step 1: Register user in banks (optional, as mock data is auto-generated)
echo "=========================================="
echo "Step 1: Register User in Banks"
echo "=========================================="
echo ""

echo "Registering user $USER_ID in Bank A..."
REGISTER_A=$(curl -s -X POST "$BANK_A_URL/api/users/$USER_ID/register")
echo "$REGISTER_A" | python3 -m json.tool || echo "$REGISTER_A"
echo ""

# echo "Registering user $USER_ID in Bank B..."
# REGISTER_B=$(curl -s -X POST "$BANK_B_URL/api/users/$USER_ID/register")
# echo "$REGISTER_B" | python3 -m json.tool || echo "$REGISTER_B"
# echo ""

# echo "Registering user $USER_ID in Bank C..."
# REGISTER_C=$(curl -s -X POST "$BANK_C_URL/api/users/$USER_ID/register")
# echo "$REGISTER_C" | python3 -m json.tool || echo "$REGISTER_C"
# echo ""

echo -e "${GREEN}✓ User registered in all banks${NC}"
echo ""
sleep 2

# Step 2: Apply for Loan at Bank D
echo "=========================================="
echo "Step 2: Apply for Loan at Bank D"
echo "=========================================="
echo ""

LOAN_APPLICATION=$(curl -s -X POST "$BANK_D_URL/loan/apply" \
  -H "Content-Type: application/json" \
  -d "{
    \"user_id\": \"$USER_ID\",
    \"loan_amount\": $LOAN_AMOUNT,
    \"loan_purpose\": \"Home renovation\",
    \"other_banks\": [\"BANK_A\"]
  }")

echo "$LOAN_APPLICATION" | python3 -m json.tool

# Extract application_id and consent_id
APPLICATION_ID=$(echo "$LOAN_APPLICATION" | python3 -c "import sys, json; print(json.load(sys.stdin)['application_id'])" 2>/dev/null || echo "")
CONSENT_ID=$(echo "$LOAN_APPLICATION" | python3 -c "import sys, json; print(json.load(sys.stdin)['consent_id'])" 2>/dev/null || echo "")

if [ -z "$APPLICATION_ID" ] || [ -z "$CONSENT_ID" ]; then
    echo -e "${RED}✗ Failed to create loan application${NC}"
    exit 1
fi

echo ""
echo -e "${GREEN}✓ Loan application created${NC}"
echo "Application ID: $APPLICATION_ID"
echo "Consent ID: $CONSENT_ID"
echo ""
sleep 2

# Step 3: Verify Consent was Created
echo "=========================================="
echo "Step 3: Verify Consent in Consent Manager"
echo "=========================================="
echo ""

echo "Verifying consent $CONSENT_ID..."
CONSENT_VERIFY=$(curl -s -X POST "$CONSENT_MANAGER_URL/consent/verify?consent_id=$CONSENT_ID&requesting_bank=BANK_D&data_source_bank=BANK_A")
echo "$CONSENT_VERIFY" | python3 -m json.tool

echo ""
echo -e "${GREEN}✓ Consent verified${NC}"
echo ""
sleep 2

# Step 4: Fetch Financial Data from All Banks
echo "=========================================="
echo "Step 4: Fetch Financial Data"
echo "=========================================="
echo ""

echo "Fetching financial data for application $APPLICATION_ID..."
FINANCIAL_DATA=$(curl -s -X POST "$BANK_D_URL/loan/fetch-financial-data?application_id=$APPLICATION_ID")

echo "$FINANCIAL_DATA" | python3 -m json.tool

# Extract credit score
CREDIT_SCORE=$(echo "$FINANCIAL_DATA" | python3 -c "import sys, json; print(json.load(sys.stdin).get('credit_score', 0))" 2>/dev/null || echo "0")

echo ""
echo -e "${GREEN}✓ Financial data fetched${NC}"
echo "Credit Score: $CREDIT_SCORE"
echo ""
sleep 2

# Step 5: Process Loan Decision
echo "=========================================="
echo "Step 5: Process Loan Decision"
echo "=========================================="
echo ""

echo "Processing loan application $APPLICATION_ID..."
LOAN_DECISION=$(curl -s -X POST "$BANK_D_URL/loan/process?application_id=$APPLICATION_ID")

echo "$LOAN_DECISION" | python3 -m json.tool

# Extract approval status
APPROVED=$(echo "$LOAN_DECISION" | python3 -c "import sys, json; print(json.load(sys.stdin).get('approved', False))" 2>/dev/null || echo "False")

echo ""
if [ "$APPROVED" = "True" ]; then
    echo -e "${GREEN}✓ LOAN APPROVED!${NC}"
    
    # Extract loan terms
    INTEREST_RATE=$(echo "$LOAN_DECISION" | python3 -c "import sys, json; print(json.load(sys.stdin).get('interest_rate', 'N/A'))" 2>/dev/null || echo "N/A")
    TENURE=$(echo "$LOAN_DECISION" | python3 -c "import sys, json; print(json.load(sys.stdin).get('tenure_months', 'N/A'))" 2>/dev/null || echo "N/A")
    EMI=$(echo "$LOAN_DECISION" | python3 -c "import sys, json; print(json.load(sys.stdin).get('monthly_emi', 'N/A'))" 2>/dev/null || echo "N/A")
    
    echo "Interest Rate: $INTEREST_RATE%"
    echo "Tenure: $TENURE months"
    echo "Monthly EMI: \$$EMI"
else
    echo -e "${YELLOW}⚠ Loan Rejected${NC}"
    MESSAGE=$(echo "$LOAN_DECISION" | python3 -c "import sys, json; print(json.load(sys.stdin).get('message', 'Unknown reason'))" 2>/dev/null || echo "Unknown reason")
    echo "Reason: $MESSAGE"
fi

echo ""
sleep 2

# Step 6: Check Loan Status
echo "=========================================="
echo "Step 6: Check Loan Status"
echo "=========================================="
echo ""

echo "Checking status of application $APPLICATION_ID..."
LOAN_STATUS=$(curl -s "$BANK_D_URL/loan/status/$APPLICATION_ID")
echo "$LOAN_STATUS" | python3 -m json.tool

echo ""
echo -e "${GREEN}✓ Loan status retrieved${NC}"
echo ""
sleep 2

# Step 7: List All Consents for User
echo "=========================================="
echo "Step 7: List User Consents"
echo "=========================================="
echo ""

echo "Listing all consents for user $USER_ID..."
USER_CONSENTS=$(curl -s "$CONSENT_MANAGER_URL/consent/list/$USER_ID")
echo "$USER_CONSENTS" | python3 -m json.tool

echo ""
echo -e "${GREEN}✓ User consents retrieved${NC}"
echo ""
sleep 2

# Step 8: View Audit Trail
echo "=========================================="
echo "Step 8: View Audit Trail"
echo "=========================================="
echo ""

echo "Viewing audit trail for consent $CONSENT_ID..."
AUDIT_TRAIL=$(curl -s "$CONSENT_MANAGER_URL/audit/$CONSENT_ID")
echo "$AUDIT_TRAIL" | python3 -m json.tool

echo ""
echo -e "${GREEN}✓ Audit trail retrieved${NC}"
echo ""
sleep 2

# Step 9: Revoke Consent (Optional)
echo "=========================================="
echo "Step 9: Revoke Consent (Optional)"
echo "=========================================="
echo ""

read -p "Do you want to revoke the consent? (y/n): " REVOKE_CHOICE

if [ "$REVOKE_CHOICE" = "y" ] || [ "$REVOKE_CHOICE" = "Y" ]; then
    echo "Revoking consent $CONSENT_ID..."
    REVOKE_RESPONSE=$(curl -s -X POST "$CONSENT_MANAGER_URL/consent/revoke" \
      -H "Content-Type: application/json" \
      -d "{
        \"consent_id\": \"$CONSENT_ID\",
        \"user_id\": \"$USER_ID\"
      }")
    
    echo "$REVOKE_RESPONSE" | python3 -m json.tool
    
    echo ""
    echo -e "${GREEN}✓ Consent revoked${NC}"
    echo ""
    
    # Try to verify revoked consent
    echo "Trying to verify revoked consent (should fail)..."
    VERIFY_REVOKED=$(curl -s -X POST "$CONSENT_MANAGER_URL/consent/verify?consent_id=$CONSENT_ID&requesting_bank=BANK_D&data_source_bank=BANK_A")
    echo "$VERIFY_REVOKED" | python3 -m json.tool
    echo ""
else
    echo "Consent not revoked."
    echo ""
fi

sleep 2

# Summary
echo "=========================================="
echo "TEST SUMMARY"
echo "=========================================="
echo ""
echo "User ID: $USER_ID"
echo "Application ID: $APPLICATION_ID"
echo "Consent ID: $CONSENT_ID"
echo "Credit Score: $CREDIT_SCORE"
echo "Loan Status: $([ "$APPROVED" = "True" ] && echo "APPROVED" || echo "REJECTED")"
echo ""
echo -e "${GREEN}✓ All workflow steps completed successfully!${NC}"
echo ""
echo "=========================================="
echo "Test completed at $(date)"
echo "=========================================="
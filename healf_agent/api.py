"""FastAPI application for the Healf product intelligence agent.

Provides HTTP endpoints for querying product information and analysis.
Includes health checks and proper error handling with CORS support.
"""

import os
from typing import Dict, Any
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

from .orchestrator import run_agent
from .schemas import AgentResponse

# Load environment variables
load_dotenv()

# Request/Response models
class ChatRequest(BaseModel):
    url: str
    question: str

class ChatResponse(BaseModel):
    answer: str
    trace: list
    tokens_used: int | None

# Initialize FastAPI app
app = FastAPI(
    title="Healf Product Intelligence Agent",
    description="API for analyzing Healf marketplace products",
    version="0.1.0"
)

# Configure CORS for localhost (Streamlit app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8501",  # Streamlit default port
        "http://localhost:3000",  # Common dev port
        "http://127.0.0.1:8501",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check() -> Dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest) -> ChatResponse:
    """Process a product query and return analysis.
    
    Args:
        request: Object containing product URL and user question
        
    Returns:
        Analysis response with answer, trace, and token usage
    """
    try:
        # Check for API key
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise HTTPException(
                status_code=500, 
                detail="ANTHROPIC_API_KEY environment variable not set"
            )
        
        # Run the agent
        response = await run_agent(request.url, request.question)
        
        # Convert to API response format
        return ChatResponse(
            answer=response.answer,
            trace=[trace_entry.model_dump() for trace_entry in response.trace],
            tokens_used=response.tokens_used
        )
        
    except ValueError as e:
        # Handle validation errors (bad URL, etc.)
        raise HTTPException(status_code=400, detail=str(e))
    
    except Exception as e:
        # Handle all other errors
        error_msg = f"Unable to process request: {str(e)}"
        raise HTTPException(status_code=500, detail=error_msg)


# Legacy endpoint for backward compatibility  
@app.post("/query")
async def legacy_query_endpoint(request: ChatRequest) -> Dict[str, Any]:
    """Legacy query endpoint - redirects to /chat."""
    response = await chat_endpoint(request)
    return response.model_dump()
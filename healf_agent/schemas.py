"""Pydantic models for data validation and serialization."""

from typing import Dict, List, Optional, Any, Union
from pydantic import BaseModel, HttpUrl, Field, ConfigDict
from datetime import datetime
from enum import Enum


class Priority(str, Enum):
    """Priority levels for recommendations."""
    HIGH = "high"
    MEDIUM = "medium" 
    LOW = "low"


class RawShopifyProduct(BaseModel):
    """Thin wrapper over Shopify JSON product response.
    
    Preserves the original structure from Shopify's API for traceability
    while providing type safety and validation.
    """
    model_config = ConfigDict(extra="allow")
    
    id: int = Field(description="Shopify product ID")
    title: str = Field(description="Product title")
    handle: str = Field(description="URL handle/slug")
    vendor: str = Field(description="Product vendor/brand")
    product_type: str = Field(description="Product type/category")
    tags: List[str] = Field(default_factory=list, description="Product tags")
    body_html: str = Field(default="", description="Product description HTML")
    variants: List[Dict[str, Any]] = Field(default_factory=list, description="Product variants")
    images: List[Dict[str, Any]] = Field(default_factory=list, description="Product images")
    options: List[Dict[str, Any]] = Field(default_factory=list, description="Product options")


class ProductVariant(BaseModel):
    """Structured representation of a Shopify product variant."""
    
    id: int = Field(description="Variant ID")
    title: str = Field(description="Variant title (e.g., 'Citrus Salt / 30 Stick Packs')")
    price: str = Field(description="Price as string (e.g., '45.00')")
    sku: Optional[str] = Field(default=None, description="Stock keeping unit")
    available: bool = Field(default=True, description="Whether variant is available")
    position: int = Field(default=1, description="Display position")
    option_values: Dict[str, str] = Field(
        default_factory=dict, 
        description="Option values (e.g., {'Flavor': 'Citrus Salt', 'Size': '30 Stick Packs'})"
    )


class StructuredPDP(BaseModel):
    """Clean, structured representation of a product detail page.
    
    This is the main working model that tools operate on, with
    normalized and parsed data from the raw Shopify response.
    """
    
    title: str = Field(description="Product title")
    vendor: str = Field(description="Brand/vendor name")
    product_type: str = Field(description="Product category")
    tags: List[str] = Field(default_factory=list, description="Product tags")
    
    description_text: str = Field(default="", description="HTML-stripped product description")
    key_benefits: List[str] = Field(
        default_factory=list, 
        description="Key benefits parsed from description"
    )
    why_healf_editorial: Optional[str] = Field(
        default=None, 
        description="Healf's editorial content about why they stock this product"
    )
    ingredients_by_variant: Dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of variant title to ingredients string"
    )
    suggested_use: Optional[str] = Field(
        default=None,
        description="Usage instructions/suggestions"
    )
    
    variants: List[ProductVariant] = Field(
        default_factory=list,
        description="Available product variants"
    )
    image_urls: List[str] = Field(
        default_factory=list,
        description="Product image URLs"
    )
    image_count: int = Field(default=0, description="Number of product images")
    
    review_count: Optional[int] = Field(default=None, description="Number of reviews")
    review_rating: Optional[float] = Field(
        default=None, 
        description="Average review rating",
        ge=0.0, 
        le=5.0
    )
    
    source_url: str = Field(description="Original product page URL")
    raw: RawShopifyProduct = Field(description="Original Shopify data for traceability")


class Recommendation(BaseModel):
    """A specific recommendation for product improvement or positioning."""
    
    change: str = Field(description="Recommended change or action")
    peer_prevalence: float = Field(
        ge=0.0, 
        le=1.0,
        description="What fraction of peer products implement this (0.0-1.0)"
    )
    priority: Priority = Field(description="Implementation priority")
    rationale: str = Field(description="Explanation for this recommendation")


class EvaluationResult(BaseModel):
    """Result of evaluating a product against specific criteria.
    
    Used by the evaluate tool to return structured assessments
    of product quality, compliance, or market positioning.
    """
    
    aspect: str = Field(description="What aspect was evaluated (e.g., 'labeling', 'ingredients')")
    score: int = Field(
        ge=1, 
        le=5,
        description="Score from 1 (poor) to 5 (excellent)"
    )
    strengths: List[str] = Field(
        default_factory=list,
        description="Things this product does well"
    )
    gaps: List[str] = Field(
        default_factory=list,
        description="Areas where the product falls short"
    )
    recommendations: List[Recommendation] = Field(
        default_factory=list,
        description="Specific recommendations for improvement"
    )


class ToolTraceEntry(BaseModel):
    """Record of a tool execution for debugging and transparency."""
    
    name: str = Field(description="Name of the tool that was executed")
    args: Dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments passed to the tool"
    )
    summary: str = Field(description="Brief summary of what the tool returned")
    duration_ms: int = Field(description="Execution time in milliseconds")


class AgentResponse(BaseModel):
    """Final response from the agent to a user query."""
    
    answer: str = Field(description="Natural language answer to the user's question")
    trace: List[ToolTraceEntry] = Field(
        default_factory=list,
        description="Execution trace showing which tools were called"
    )
    tokens_used: Optional[int] = Field(
        default=None,
        description="Total tokens consumed by LLM calls"
    )


# Legacy models for backward compatibility
class Query(BaseModel):
    """User query about a Healf product."""
    product_url: HttpUrl = Field(description="URL of the Healf product page")
    question: str = Field(description="Natural language question about the product")
    context: Optional[Dict[str, Any]] = Field(
        default=None, 
        description="Additional context or constraints"
    )


class ProductData(BaseModel):
    """Legacy structured data model - use StructuredPDP for new code."""
    url: HttpUrl
    title: str
    price: Optional[str] = None
    description: Optional[str] = None
    ingredients: Optional[List[str]] = None
    benefits: Optional[List[str]] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    images: List[HttpUrl] = Field(default_factory=list)
    reviews: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    extracted_at: datetime = Field(default_factory=datetime.now)


class ComparisonData(BaseModel):
    """Data comparing a product to peers or standards."""
    target_product: Union[ProductData, StructuredPDP]
    comparable_products: List[Union[ProductData, StructuredPDP]] = Field(default_factory=list)
    comparison_metrics: Dict[str, Any] = Field(default_factory=dict)
    insights: List[str] = Field(default_factory=list)


class Response(BaseModel):
    """Legacy agent response - use AgentResponse for new code."""
    query: Query
    answer: str = Field(description="Natural language answer to the question")
    confidence: float = Field(
        ge=0.0, le=1.0, 
        description="Confidence score for the answer"
    )
    sources: List[str] = Field(
        default_factory=list,
        description="Source URLs or references used"
    )
    product_data: Optional[Union[ProductData, StructuredPDP]] = None
    comparison_data: Optional[ComparisonData] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    generated_at: datetime = Field(default_factory=datetime.now)


class CacheEntry(BaseModel):
    """Cache entry for storing processed data."""
    key: str
    data: Dict[str, Any]
    expires_at: datetime
    created_at: datetime = Field(default_factory=datetime.now)
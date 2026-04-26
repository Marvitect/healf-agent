"""Standards compliance and quality assessment tools.

Uses Claude Sonnet to evaluate Healf products against comprehensive criteria
including completeness, quality, compliance, and marketplace standards.
Provides structured assessments with scores, strengths, gaps, and recommendations.
"""

import os
import json
from typing import Dict, List, Any, Optional, Literal
from pathlib import Path
from anthropic import AsyncAnthropic

from ..schemas import StructuredPDP, EvaluationResult, Recommendation, Priority

# Model configuration - can be overridden via environment variable
DEFAULT_MODEL = "claude-sonnet-4-5"

# Evaluation aspects supported by the tool
EvaluationAspect = Literal[
    "completeness",
    "description_quality", 
    "ingredient_disclosure",
    "imagery",
    "review_presence",
    "editorial_voice",
    "seo_signals",
    "free_text"
]

# Global cache for standards content
_STANDARDS_CACHE: Optional[str] = None


class EvaluationError(Exception):
    """Raised when evaluation fails or cannot be parsed."""
    pass


async def evaluate_pdp(
    pdp: StructuredPDP, 
    aspect: EvaluationAspect,
    peer_context: Optional[dict] = None,
    user_question: Optional[str] = None
) -> EvaluationResult:
    """Evaluate a structured product against specific criteria.
    
    Uses Claude Sonnet to assess product quality, completeness, and 
    marketplace positioning against Healf standards and peer context.
    
    Args:
        pdp: Structured product data to evaluate
        aspect: Specific aspect to evaluate (completeness, quality, etc.)
        peer_context: Optional context about peer products for comparison
        user_question: For free_text evaluation, the original user question
        
    Returns:
        EvaluationResult with score, strengths, gaps, and recommendations
        
    Raises:
        EvaluationError: If evaluation fails or response cannot be parsed
        
    Example:
        >>> result = await evaluate_pdp(pdp, "completeness")
        >>> print(f"Score: {result.score}/5")
        >>> print(f"Strengths: {result.strengths}")
    """
    # Load standards content
    standards_content = _get_standards_content()
    
    # Initialize Claude client
    model = os.getenv("HEALF_AGENT_MODEL", DEFAULT_MODEL)
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise EvaluationError("ANTHROPIC_API_KEY environment variable is required")
    
    client = AsyncAnthropic(api_key=api_key)
    
    # Build evaluation prompt
    system_prompt = _build_system_prompt(standards_content)
    user_prompt = _build_user_prompt(pdp, aspect, peer_context, user_question)
    
    try:
        # Call Claude
        response = await client.messages.create(
            model=model,
            max_tokens=2000,
            temperature=0.1,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}]
        )
        
        # Parse response
        response_text = response.content[0].text
        result = _parse_evaluation_response(response_text, aspect)
        
        return result
        
    except json.JSONDecodeError:
        # Retry with stricter prompt
        try:
            stricter_prompt = user_prompt + "\n\nIMPORTANT: Respond with valid JSON only, no other text."
            
            response = await client.messages.create(
                model=model,
                max_tokens=2000,
                temperature=0.0,
                system=system_prompt,
                messages=[{"role": "user", "content": stricter_prompt}]
            )
            
            response_text = response.content[0].text
            result = _parse_evaluation_response(response_text, aspect)
            return result
            
        except json.JSONDecodeError as e:
            raise EvaluationError(f"Failed to parse evaluation response after retry: {e}")
    
    except Exception as e:
        raise EvaluationError(f"Evaluation failed: {e}")


def _get_standards_content() -> str:
    """Load and cache Healf standards content."""
    global _STANDARDS_CACHE
    
    if _STANDARDS_CACHE is None:
        try:
            # Load from data/healf_standards.md
            standards_path = Path(__file__).parent.parent.parent / "data" / "healf_standards.md"
            if standards_path.exists():
                _STANDARDS_CACHE = standards_path.read_text()
            else:
                # Fallback to minimal standards
                _STANDARDS_CACHE = _get_default_standards()
        except Exception as e:
            print(f"Warning: Could not load standards file: {e}")
            _STANDARDS_CACHE = _get_default_standards()
    
    return _STANDARDS_CACHE


def _get_default_standards() -> str:
    """Default standards content when file is not available."""
    return """# Healf Product Standards

## Product Page Completeness
- Product title should be clear and descriptive
- High-quality product images (minimum 3-5 images)
- Detailed product description with key benefits
- Clear ingredient disclosure
- Usage instructions
- Editorial "Why [Brand] is Healf" section

## Description Quality
- Professional, informative tone
- British English spelling and terminology
- Clear structure with logical flow
- Appropriate length (150-500 words)
- Focus on benefits and differentiation

## Ingredient Disclosure
- Complete ingredient lists for all variants
- Clear labeling of allergens
- Nutritional information where applicable
- Quality certifications mentioned

## Review Standards
- Encourage customer reviews
- Aim for 10+ reviews per product
- Maintain 4.0+ average rating
- Respond to customer concerns

## Editorial Voice
- "Why [Brand] is Healf" section explaining curation rationale
- Consistent with Healf's health-focused positioning
- Educational and trustworthy tone
"""


def _build_system_prompt(standards_content: str) -> str:
    """Build system prompt for Claude evaluation."""
    return f"""You are an evaluator for Healf's product intelligence agent. You assess product pages against Healf's marketplace standards and provide structured feedback.

Your role is to:
- Evaluate product pages objectively against established standards
- Identify strengths and areas for improvement
- Provide actionable recommendations with clear rationale
- Consider peer context when provided

Standards Reference:
{standards_content}

Response Format:
You must respond with a valid JSON object matching this exact structure:
{{
    "aspect": "the aspect being evaluated",
    "score": <integer 1-5>,
    "strengths": ["strength 1", "strength 2", ...],
    "gaps": ["gap 1", "gap 2", ...], 
    "recommendations": [
        {{
            "change": "specific recommendation",
            "peer_prevalence": <float 0.0-1.0>,
            "priority": "high|medium|low",
            "rationale": "explanation for this recommendation"
        }}
    ]
}}

Guidelines:
- Use British English spelling throughout
- Scores: 1=Poor, 2=Below Average, 3=Average, 4=Good, 5=Excellent  
- Be specific and actionable in recommendations
- Consider marketplace context and competitor practices
- Focus on customer value and conversion optimization"""


def _build_user_prompt(
    pdp: StructuredPDP, 
    aspect: str,
    peer_context: Optional[dict],
    user_question: Optional[str]
) -> str:
    """Build user prompt for specific evaluation."""
    # Serialize PDP data for Claude
    pdp_json = pdp.model_dump_json(indent=2)
    
    prompt = f"""Please evaluate this Healf product page data for: {aspect}

Product Data:
{pdp_json}"""
    
    if peer_context:
        peer_json = json.dumps(peer_context, indent=2)
        prompt += f"""

Peer Context:
{peer_json}"""
    
    if user_question and aspect == "free_text":
        prompt += f"""

Original User Question: {user_question}
Please evaluate how well this product page would help answer this specific question."""
    
    # Add aspect-specific guidance
    aspect_guidance = _get_aspect_guidance(aspect)
    if aspect_guidance:
        prompt += f"""

Evaluation Focus:
{aspect_guidance}"""
    
    return prompt


def _get_aspect_guidance(aspect: str) -> str:
    """Get specific guidance for each evaluation aspect."""
    guidance = {
        "completeness": """
Assess whether all standard product page sections are present and adequately filled:
- Product title and metadata
- Product images (quantity and variety)
- Description with key benefits
- Ingredient disclosure
- Usage instructions
- Editorial "Why [Brand] is Healf" content
- Variant information
Consider what's missing vs marketplace standards.""",
        
        "description_quality": """
Evaluate the product description for:
- Clarity and readability
- Professional tone appropriate for health/wellness
- Logical structure and flow
- Appropriate length (not too brief or verbose)
- Focus on customer benefits
- British English usage
- Compelling and trustworthy voice""",
        
        "ingredient_disclosure": """
Assess ingredient transparency and completeness:
- Are ingredients clearly listed for all variants?
- Is nutritional information provided where relevant?
- Are allergens properly disclosed?
- Is the source/quality of ingredients mentioned?
- Are there any gaps that might concern health-conscious customers?""",
        
        "imagery": """
Evaluate product imagery:
- Quantity of images (ideal: 3-5+ images)
- Variety (product shots, lifestyle, ingredients, packaging)
- Professional quality indicators
- How this compares to peer products in the category""",
        
        "review_presence": """
Assess review and social proof elements:
- Number of reviews (if any)
- Average rating quality
- How this compares to category norms
- Impact on customer confidence and conversion""",
        
        "editorial_voice": """
Evaluate the "Why [Brand] is Healf" editorial section:
- Is the editorial content present and well-written?
- Does it clearly explain Healf's curation rationale?
- Is the tone consistent with health/wellness positioning?
- Does it add customer value and build trust?""",
        
        "seo_signals": """
Assess SEO and discoverability factors:
- Product title clarity and keyword relevance
- Description length and structure
- Use of relevant health/wellness terminology
- Structured data presence (if detectable)
- Overall findability factors""",
        
        "free_text": """
Evaluate holistically based on the user's specific question. Consider:
- How well the available product data addresses their query
- What information gaps might prevent a complete answer
- Overall product page quality for customer decision-making"""
    }
    
    return guidance.get(aspect, "")


def _parse_evaluation_response(response_text: str, aspect: str) -> EvaluationResult:
    """Parse Claude's JSON response into EvaluationResult."""
    try:
        # Extract JSON from response (in case there's extra text)
        json_start = response_text.find('{')
        json_end = response_text.rfind('}') + 1
        
        if json_start == -1 or json_end == 0:
            raise json.JSONDecodeError("No JSON found in response", response_text, 0)
        
        json_text = response_text[json_start:json_end]
        data = json.loads(json_text)
        
        # Convert recommendations to Recommendation objects
        recommendations = []
        for rec_data in data.get('recommendations', []):
            rec = Recommendation(
                change=rec_data['change'],
                peer_prevalence=rec_data['peer_prevalence'], 
                priority=Priority(rec_data['priority']),
                rationale=rec_data['rationale']
            )
            recommendations.append(rec)
        
        return EvaluationResult(
            aspect=aspect,  # Use the input aspect to ensure consistency
            score=data['score'],
            strengths=data.get('strengths', []),
            gaps=data.get('gaps', []),
            recommendations=recommendations
        )
        
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        raise EvaluationError(f"Failed to parse evaluation response: {e}")


# Legacy class for backward compatibility  
class HealfProductEvaluator:
    """Legacy evaluator class - use evaluate_pdp function for new code."""
    
    def __init__(self, standards_path: Optional[str] = None):
        """Initialize evaluator with standards database."""
        pass
        
    async def evaluate_product(self, product_data: Any) -> Dict[str, Any]:
        """Legacy method - use evaluate_pdp for new implementations."""
        pass
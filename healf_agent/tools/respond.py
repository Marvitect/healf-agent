"""Natural language response generation tools.

Composes final answers to user questions using analysis results
from other tools. Generates context-aware, concise responses in
British English that match the scope of the question.
"""

import os
import json
from typing import Dict, Any, Optional
from anthropic import AsyncAnthropic

# Model configuration
DEFAULT_MODEL = "claude-sonnet-4-5"


async def compose_response(
    question: str,
    findings: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None
) -> str:
    """Compose final natural language response to user question.
    
    Takes the user's question and all tool outputs gathered during
    the investigation to produce a clear, concise answer that matches
    the scope of the question.
    
    Args:
        question: Original user question
        findings: Dict containing outputs from all tools used
        context: Optional additional context for response generation
        
    Returns:
        Natural language answer in British English
        
    Example:
        >>> findings = {
        ...     "product_data": structured_pdp,
        ...     "evaluation": eval_result,
        ...     "peers": peer_comparison
        ... }
        >>> answer = await compose_response("Is this product vegan?", findings)
        >>> print(answer)
        "Based on the ingredient analysis, this product is suitable for vegans..."
    """
    # Initialize Claude client
    model = os.getenv("HEALF_AGENT_MODEL", DEFAULT_MODEL)
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY environment variable is required")
    
    client = AsyncAnthropic(api_key=api_key)
    
    # Build system prompt
    system_prompt = _build_system_prompt()
    
    # Build user prompt with question and findings
    user_prompt = _build_user_prompt(question, findings, context)
    
    try:
        # Generate response
        response = await client.messages.create(
            model=model,
            max_tokens=1000,
            temperature=0.2,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}]
        )
        
        answer = response.content[0].text.strip()
        return answer
        
    except Exception as e:
        # Fallback to simple answer if LLM fails
        return _generate_fallback_response(question, findings)


def _build_system_prompt() -> str:
    """Build system prompt for response generation."""
    return """You are a helpful assistant that provides clear, concise answers about health and wellness products on the Healf marketplace.

Your role:
- Answer user questions about specific products based on analysis data
- Use British English spelling and terminology
- Match your response length to the question scope:
  * Short, direct answers for factual lookups (1-2 sentences)
  * More detailed responses for evaluation or comparison questions (2-4 paragraphs)
- Be helpful but honest about limitations in available data
- Focus on information that's most relevant to the user's specific question

Guidelines:
- Use British English (e.g., "optimise", "colour", "realise")
- Avoid em-dashes (—) - use regular hyphens (-) instead
- Be conversational but professional
- Cite specific data points when relevant
- If data is incomplete, acknowledge this clearly
- For health products, avoid making medical claims"""


def _build_user_prompt(
    question: str, 
    findings: Dict[str, Any], 
    context: Optional[Dict[str, Any]]
) -> str:
    """Build user prompt with question and analysis findings."""
    prompt = f"User Question: {question}\n\n"
    
    # Add findings from each tool
    # Prefer the structured PDP, but fall back to the raw JSON-LD payload
    # if the orchestrator only managed to call fetch_product_data. The
    # JSON-LD payload already carries the fields the response needs
    # (title, vendor, description, images, reviews) so the agent can still
    # answer factual questions even when structure_pdp was skipped.
    pdp = findings.get("product_data")
    raw = findings.get("raw_product")

    if pdp is not None or raw is not None:
        title = getattr(pdp, "title", None) or getattr(raw, "title", "")
        vendor = getattr(pdp, "vendor", None) or getattr(raw, "vendor", "")
        product_type = (
            getattr(pdp, "product_type", None)
            or getattr(raw, "product_type", "")
        )
        source_url = getattr(pdp, "source_url", None) or ""
        image_count = (
            getattr(pdp, "image_count", None)
            if pdp is not None
            else len(getattr(raw, "images", []) or [])
        )
        review_count = (
            getattr(pdp, "review_count", None)
            if pdp is not None
            else getattr(raw, "review_count", None)
        )
        review_rating = (
            getattr(pdp, "review_rating", None)
            if pdp is not None
            else getattr(raw, "review_rating", None)
        )
        description_text = (
            getattr(pdp, "description_text", None)
            if pdp is not None
            else _strip_basic_html(getattr(raw, "body_html", "") or "")
        )
        key_benefits = getattr(pdp, "key_benefits", []) or []
        ingredients_by_variant = getattr(pdp, "ingredients_by_variant", {}) or {}
        suggested_use = getattr(pdp, "suggested_use", None)

        prompt += "Product Information:\n"
        prompt += f"- Title: {title}\n"
        prompt += f"- Brand: {vendor}\n"
        if product_type:
            prompt += f"- Type: {product_type}\n"
        if source_url:
            prompt += f"- Source URL: {source_url}\n"
        if image_count is not None:
            prompt += f"- Image count: {image_count}\n"

        if review_count is not None:
            if review_rating is not None:
                prompt += (
                    f"- Reviews: {review_count} review(s), "
                    f"average rating {review_rating:.1f}/5\n"
                )
            else:
                prompt += f"- Reviews: {review_count} review(s)\n"
        else:
            prompt += "- Reviews: not available in extracted data\n"

        if description_text:
            prompt += f"- Description: {description_text}\n"

        if key_benefits:
            prompt += f"- Key Benefits: {', '.join(key_benefits)}\n"

        if ingredients_by_variant:
            prompt += (
                f"- Ingredients Available: Yes "
                f"(for {len(ingredients_by_variant)} variant(s))\n"
            )

        if suggested_use:
            prompt += f"- Usage Instructions: {suggested_use}\n"

        prompt += (
            "\nExtraction note: This data was extracted from JSON-LD on the "
            "product page. Long-form description, per-variant ingredient "
            "lists, and editorial sections are not available in the JSON-LD "
            "payload. If the user asks about something not present above, "
            "say so honestly rather than guessing.\n\n"
        )
    
    if "evaluation" in findings:
        eval_result = findings["evaluation"]
        prompt += f"Quality Evaluation ({eval_result.aspect}):\n"
        prompt += f"- Score: {eval_result.score}/5\n"
        
        if eval_result.strengths:
            prompt += f"- Strengths: {', '.join(eval_result.strengths[:3])}\n"
        
        if eval_result.gaps:
            prompt += f"- Areas for improvement: {', '.join(eval_result.gaps[:3])}\n"
        
        prompt += "\n"
    
    if "peers" in findings:
        peers = findings["peers"]
        if peers.get("peer_count", 0) > 0:
            prompt += f"Peer Comparison ({peers['collection_handle']} category):\n"
            prompt += f"- Compared against {peers['peer_count']} similar products\n"
            
            aggregate = peers.get("aggregate", {})
            if "avg_description_words" in aggregate:
                prompt += f"- Category avg description length: {aggregate['avg_description_words']} words\n"
            if "editorial_section_prevalence" in aggregate:
                prompt += f"- Editorial content prevalence: {aggregate['editorial_section_prevalence']:.0%}\n"
            if "avg_image_count" in aggregate:
                prompt += f"- Category avg images: {aggregate['avg_image_count']:.1f}\n"
            
            if peers.get("fields_missing_in_current_vs_peers"):
                prompt += f"- Missing vs peers: {', '.join(peers['fields_missing_in_current_vs_peers'])}\n"
        
        prompt += "\n"
    
    # Add any additional context
    if context:
        prompt += f"Additional Context:\n{json.dumps(context, indent=2)}\n\n"
    
    prompt += "Please provide a helpful answer based on this analysis."
    
    return prompt


def _strip_basic_html(html: str) -> str:
    """Strip HTML tags from a short string for prompt embedding."""
    if not html:
        return ""
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(html, "html.parser").get_text(separator=" ").strip()
    except Exception:
        return html


def _generate_fallback_response(question: str, findings: Dict[str, Any]) -> str:
    """Generate simple fallback response if LLM fails."""
    if "product_data" in findings:
        pdp = findings["product_data"]
        return f"I found information about {pdp.title} by {pdp.vendor}, but I'm unable to provide a detailed analysis at the moment. Please try again later."
    
    return "I'm sorry, I encountered an issue analysing this product. Please try again later."
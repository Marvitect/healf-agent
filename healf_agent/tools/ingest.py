"""Data extraction and structuring tools.

Transforms raw Shopify product data into clean, structured representations
suitable for analysis and response generation. Handles Healf-specific
content patterns and gracefully degrades when sections are missing.
"""

from typing import Dict, List, Any, Optional
from bs4 import BeautifulSoup, NavigableString, Tag
import re

from ..schemas import RawShopifyProduct, StructuredPDP, ProductVariant


def structure_pdp(
    raw: RawShopifyProduct, 
    source_url: str,
    html_soup: Optional[BeautifulSoup] = None,
    review_count: Optional[int] = None,
    review_rating: Optional[float] = None
) -> StructuredPDP:
    """Transform raw Shopify product data into structured format.
    
    Parses Healf-specific content patterns from product descriptions
    including key benefits, editorial content, ingredients by variant,
    and usage instructions.
    
    Args:
        raw: Raw Shopify product data
        source_url: Original product page URL
        html_soup: Optional BeautifulSoup object for additional parsing
        review_count: Optional review count (from external source)
        review_rating: Optional average rating (from external source)
        
    Returns:
        StructuredPDP with clean, parsed product data
        
    Example:
        >>> raw_product = RawShopifyProduct(...)
        >>> structured = structure_pdp(raw_product, "https://healf.com/products/example")
        >>> print(structured.key_benefits)
        ["Supports immune function", "Natural energy boost"]
    """
    try:
        # Extract description content
        description_text = _strip_html_description(raw.body_html)
        
        # Parse structured sections from description
        key_benefits = _extract_key_benefits(description_text)
        why_healf_editorial = _extract_why_healf_editorial(description_text, raw.vendor)
        ingredients_by_variant = _extract_ingredients_by_variant(description_text, raw.variants)
        suggested_use = _extract_suggested_use(description_text)
        
        # Process variants
        variants = _process_variants(raw.variants)
        
        # Process images
        image_urls, image_count = _process_images(raw.images)

        # Defensively pull review data from the raw product if not provided.
        # The JSON-LD extractor in navigate.py attaches review_count and
        # review_rating directly to RawShopifyProduct (extra fields allowed).
        if review_count is None:
            review_count = getattr(raw, "review_count", None)
        if review_rating is None:
            review_rating = getattr(raw, "review_rating", None)

        return StructuredPDP(
            title=raw.title,
            vendor=raw.vendor,
            product_type=raw.product_type,
            tags=raw.tags,
            description_text=description_text,
            key_benefits=key_benefits,
            why_healf_editorial=why_healf_editorial,
            ingredients_by_variant=ingredients_by_variant,
            suggested_use=suggested_use,
            variants=variants,
            image_urls=image_urls,
            image_count=image_count,
            review_count=review_count,
            review_rating=review_rating,
            source_url=source_url,
            raw=raw
        )
        
    except Exception as e:
        print(f"Error structuring PDP for {raw.title}: {e}")
        # Return minimal structure on error
        return StructuredPDP(
            title=raw.title,
            vendor=raw.vendor,
            product_type=raw.product_type,
            tags=raw.tags,
            description_text=_strip_html_description(raw.body_html),
            review_count=review_count if review_count is not None else getattr(raw, "review_count", None),
            review_rating=review_rating if review_rating is not None else getattr(raw, "review_rating", None),
            source_url=source_url,
            raw=raw
        )


def _strip_html_description(body_html: str) -> str:
    """Strip HTML and clean up description text.
    
    Preserves paragraph structure as double newlines and collapses
    other whitespace while maintaining readability.
    """
    if not body_html:
        return ""
    
    try:
        soup = BeautifulSoup(body_html, 'html.parser')
        
        # Replace paragraph tags with double newlines
        for p in soup.find_all(['p', 'div', 'br']):
            if p.name in ['p', 'div']:
                p.replace_with(p.get_text() + '\n\n')
            else:  # br
                p.replace_with('\n')
        
        # Get text and clean up
        text = soup.get_text()
        
        # Collapse multiple whitespace but preserve paragraph breaks
        lines = []
        for line in text.split('\n'):
            line = re.sub(r'\s+', ' ', line.strip())
            if line:
                lines.append(line)
        
        # Join with single newlines, but preserve double newlines for paragraphs
        result = '\n'.join(lines)
        result = re.sub(r'\n\s*\n\s*\n+', '\n\n', result)  # Normalize paragraph breaks
        
        return result.strip()
        
    except Exception as e:
        print(f"Error stripping HTML: {e}")
        return body_html


def _extract_key_benefits(description: str) -> List[str]:
    """Extract key benefits from description text.
    
    Looks for "Key Benefits" section and parses bullet points.
    """
    if not description:
        return []
    
    try:
        # Look for various benefit section headings
        benefit_patterns = [
            r'key\s+benefits?\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'benefits?\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'what\s+are\s+the\s+benefits?\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
        ]
        
        for pattern in benefit_patterns:
            match = re.search(pattern, description, re.IGNORECASE | re.DOTALL)
            if match:
                benefits_text = match.group(1).strip()
                return _parse_bullet_list(benefits_text)
        
        return []
        
    except Exception as e:
        print(f"Error extracting key benefits: {e}")
        return []


def _extract_why_healf_editorial(description: str, vendor: str) -> Optional[str]:
    """Extract 'Why [Brand] is Healf' editorial content."""
    if not description or not vendor:
        return None
    
    try:
        # Look for "Why [Brand] is Healf" section
        pattern = rf'why\s+{re.escape(vendor)}\s+is\s+healf\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)'
        match = re.search(pattern, description, re.IGNORECASE | re.DOTALL)
        
        if match:
            editorial = match.group(1).strip()
            # Clean up and return first paragraph(s)
            lines = [line.strip() for line in editorial.split('\n') if line.strip()]
            if lines:
                return ' '.join(lines)
        
        return None
        
    except Exception as e:
        print(f"Error extracting why Healf editorial: {e}")
        return None


def _extract_ingredients_by_variant(description: str, raw_variants: List[Dict[str, Any]]) -> Dict[str, str]:
    """Extract ingredients, organized by variant if multiple exist."""
    if not description:
        return {}
    
    try:
        # Look for ingredients section
        ingredients_patterns = [
            r'ingredients?\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'what\'?s\s+inside\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'contains?\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
        ]
        
        for pattern in ingredients_patterns:
            match = re.search(pattern, description, re.IGNORECASE | re.DOTALL)
            if match:
                ingredients_text = match.group(1).strip()
                
                # Check if ingredients are split by variant/flavor
                variant_titles = [v.get('title', '') for v in raw_variants if v.get('title')]
                
                # Look for variant-specific ingredients
                ingredients_by_variant = {}
                found_variant_specific = False
                
                for variant_title in variant_titles:
                    # Extract flavor/variant name (often first part before /)
                    variant_name = variant_title.split('/')[0].strip()
                    if variant_name:
                        # Look for this variant in ingredients text
                        variant_pattern = rf'{re.escape(variant_name)}\s*:?\s*([^\n]*(?:\n(?!\s*[A-Z][^:]*:)[^\n]*)*)'
                        variant_match = re.search(variant_pattern, ingredients_text, re.IGNORECASE)
                        
                        if variant_match:
                            ingredients_by_variant[variant_title] = variant_match.group(1).strip()
                            found_variant_specific = True
                
                # If no variant-specific ingredients found, use single list
                if not found_variant_specific:
                    cleaned_ingredients = re.sub(r'\s+', ' ', ingredients_text).strip()
                    if cleaned_ingredients:
                        ingredients_by_variant['default'] = cleaned_ingredients
                
                return ingredients_by_variant
        
        return {}
        
    except Exception as e:
        print(f"Error extracting ingredients: {e}")
        return {}


def _extract_suggested_use(description: str) -> Optional[str]:
    """Extract suggested use or how to use instructions."""
    if not description:
        return None
    
    try:
        # Look for usage instruction sections
        use_patterns = [
            r'suggested\s+use\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'how\s+to\s+use\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'directions?\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
            r'usage\s*:?\s*\n(.*?)(?=\n\s*\n|\n\s*[A-Z][^:]*:|$)',
        ]
        
        for pattern in use_patterns:
            match = re.search(pattern, description, re.IGNORECASE | re.DOTALL)
            if match:
                usage_text = match.group(1).strip()
                # Clean up and return
                lines = [line.strip() for line in usage_text.split('\n') if line.strip()]
                if lines:
                    return ' '.join(lines)
        
        return None
        
    except Exception as e:
        print(f"Error extracting suggested use: {e}")
        return None


def _parse_bullet_list(text: str) -> List[str]:
    """Parse bullet points from text."""
    if not text:
        return []
    
    # Split by common bullet markers
    lines = text.split('\n')
    bullets = []
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
            
        # Remove common bullet markers
        line = re.sub(r'^[•\-\*\+]\s*', '', line)
        line = re.sub(r'^\d+\.\s*', '', line)  # numbered lists
        
        if line:
            bullets.append(line)
    
    return bullets


def _process_variants(raw_variants: List[Dict[str, Any]]) -> List[ProductVariant]:
    """Process raw Shopify variants into ProductVariant models."""
    variants = []
    
    for variant_data in raw_variants:
        try:
            # Extract option values from variant
            option_values = {}
            for i, option_value in enumerate(variant_data.get('option_values', [])):
                option_key = f"option{i+1}"  # Shopify uses option1, option2, etc.
                if option_value:
                    option_values[option_key] = str(option_value)
            
            # Also try to parse from title if available
            title = variant_data.get('title', '')
            if title and '/' in title:
                parts = [part.strip() for part in title.split('/')]
                if len(parts) >= 2:
                    option_values['flavor'] = parts[0]
                    option_values['size'] = parts[1]
            
            variant = ProductVariant(
                id=variant_data.get('id', 0),
                title=title,
                price=str(variant_data.get('price', '0.00')),
                sku=variant_data.get('sku'),
                available=variant_data.get('available', True),
                position=variant_data.get('position', 1),
                option_values=option_values
            )
            variants.append(variant)
            
        except Exception as e:
            print(f"Error processing variant {variant_data.get('id')}: {e}")
            continue
    
    return variants


def _process_images(raw_images: List[Dict[str, Any]]) -> tuple[List[str], int]:
    """Process raw Shopify images into URL list and count."""
    image_urls = []
    
    for image_data in raw_images:
        try:
            # Shopify images have 'src' field
            src = image_data.get('src')
            if src:
                image_urls.append(src)
        except Exception as e:
            print(f"Error processing image: {e}")
            continue
    
    return image_urls, len(image_urls)


# Legacy class for backward compatibility
class HealfDataIngestor:
    """Legacy data ingestor - use structure_pdp function for new code."""
    
    def __init__(self):
        """Initialize ingestor with extraction patterns."""
        pass
        
    async def extract_product_data(self, html_content: str, url: str) -> Dict[str, Any]:
        """Legacy method - use structure_pdp for new implementations."""
        # This would need to be implemented if legacy compatibility is required
        pass
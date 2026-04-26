"""Competitor and peer product analysis tools.

Identifies and analyzes similar products within the Healf marketplace
for category-level comparison and benchmarking. Provides aggregate
statistics and insights for competitive positioning.
"""

import asyncio
import re
from typing import Dict, List, Any, Optional
import httpx

from ..schemas import StructuredPDP
from .navigate import fetch_product_data, ProductNotFoundError, NavigationError
from .ingest import structure_pdp


async def compare_to_category_peers(pdp: StructuredPDP, n: int = 5) -> dict:
    """Compare product to category peers within Healf marketplace.
    
    Identifies the most relevant collection, fetches peer products,
    and computes aggregate statistics for competitive benchmarking.
    
    Args:
        pdp: Structured product data to compare
        n: Maximum number of peer products to analyze (capped at 5)
        
    Returns:
        Dict with collection info, peer summaries, and aggregate stats
        
    Example:
        >>> peers = await compare_to_category_peers(pdp, n=3)
        >>> print(f"Found {peers['peer_count']} peers in {peers['collection_handle']}")
        >>> print(f"Avg description: {peers['aggregate']['avg_description_words']} words")
    """
    n = min(n, 5)  # Cap at 5 for performance

    # MVP: healf.com is a custom Next.js frontend; the legacy Shopify
    # /collections/{handle}/products.json endpoint is not exposed and
    # peer extraction would require DOM-level scraping. Short-circuit
    # with a documented empty context until that work is done.
    return {
        "collection_handle": None,
        "peer_count": 0,
        "peers_summary": [],
        "aggregate": {},
        "fields_present_in_all_peers": [],
        "fields_missing_in_current_vs_peers": [],
        "note": (
            "Peer comparison currently unavailable on healf.com - "
            "collections endpoint requires DOM-level extraction. "
            "Scoped for next iteration."
        ),
    }

    # Unreachable below; preserved for the next iteration when peer
    # extraction is reimplemented.
    try:
        # 1. Identify collection handle
        collection_handle = _identify_collection_handle(pdp)
        
        # 2. Fetch collection products
        peer_products = await _fetch_collection_products(collection_handle, n + 1)  # +1 to exclude self
        
        # Remove current product if present
        peer_products = [p for p in peer_products if p.get('handle') != _extract_handle_from_url(pdp.source_url)]
        peer_products = peer_products[:n]
        
        if not peer_products:
            return _empty_peer_context(collection_handle, "No peer products found in collection")
        
        # 3. Fetch and structure peer PDPs in parallel
        peer_pdps = await _fetch_peer_pdps(peer_products)
        
        if not peer_pdps:
            return _empty_peer_context(collection_handle, "Failed to fetch peer product data")
        
        # 4. Compute aggregate statistics
        aggregate_stats = _compute_aggregate_stats(peer_pdps)
        
        # 5. Analyze field presence
        fields_analysis = _analyze_field_presence(pdp, peer_pdps)
        
        # 6. Create peer summaries
        peer_summaries = [
            {
                "title": peer.title,
                "vendor": peer.vendor,
                "review_count": peer.review_count,
                "review_rating": peer.review_rating,
                "image_count": peer.image_count,
                "description_words": len(peer.description_text.split()) if peer.description_text else 0,
                "has_editorial": peer.why_healf_editorial is not None,
                "has_ingredients": bool(peer.ingredients_by_variant)
            }
            for peer in peer_pdps
        ]
        
        return {
            "collection_handle": collection_handle,
            "peer_count": len(peer_pdps),
            "peers_summary": peer_summaries,
            "aggregate": aggregate_stats,
            "fields_present_in_all_peers": fields_analysis["present_in_all"],
            "fields_missing_in_current_vs_peers": fields_analysis["missing_in_current"]
        }
        
    except Exception as e:
        print(f"Error comparing to category peers: {e}")
        return _empty_peer_context("unknown", f"Error: {str(e)}")


def _identify_collection_handle(pdp: StructuredPDP) -> str:
    """Identify the most specific collection handle for the product."""
    # Check tags for collection-like handles
    for tag in pdp.tags:
        # Look for slug-like tags (lowercase, hyphens, no spaces)
        if re.match(r'^[a-z0-9-]+$', tag.lower()) and len(tag) > 2:
            # Prioritize specific supplement/health categories
            if any(keyword in tag.lower() for keyword in [
                'supplement', 'vitamin', 'mineral', 'probiotic', 'protein', 
                'electrolyte', 'nootropic', 'adaptogen', 'omega', 'collagen'
            ]):
                return tag.lower().replace(' ', '-')
    
    # Check product_type
    if pdp.product_type:
        # Convert to slug format
        handle = re.sub(r'[^\w\s-]', '', pdp.product_type.lower())
        handle = re.sub(r'[-\s]+', '-', handle).strip('-')
        if handle:
            return handle
    
    # Fallback to analyzing title for category keywords
    title_lower = pdp.title.lower()
    category_keywords = {
        'electrolyte': 'electrolytes',
        'probiotic': 'probiotics', 
        'vitamin': 'vitamins',
        'protein': 'protein',
        'omega': 'omega-oils',
        'collagen': 'collagen',
        'nootropic': 'nootropics',
        'adaptogen': 'adaptogens',
        'supplement': 'supplements'
    }
    
    for keyword, collection in category_keywords.items():
        if keyword in title_lower:
            return collection
    
    # Final fallback
    return 'supplements'


async def _fetch_collection_products(collection_handle: str, limit: int = 6) -> List[Dict[str, Any]]:
    """Fetch products from a Healf collection."""
    candidate_handles = [
        collection_handle,
        f"{collection_handle}s",  # Try plural
        collection_handle.rstrip('s'),  # Try singular
        'supplements',  # Fallback
        'all'  # Final fallback
    ]
    
    async with httpx.AsyncClient() as client:
        for handle in candidate_handles:
            try:
                url = f"https://healf.com/collections/{handle}/products.json"
                response = await client.get(
                    url,
                    timeout=10.0,
                    headers={'User-Agent': 'Healf Product Intelligence Agent/1.0'}
                )
                
                if response.status_code == 200:
                    data = response.json()
                    products = data.get('products', [])
                    
                    if products:
                        print(f"Found {len(products)} products in collection '{handle}'")
                        return products[:limit]
                        
                elif response.status_code != 404:
                    print(f"Unexpected status {response.status_code} for collection '{handle}'")
                    
            except Exception as e:
                print(f"Error fetching collection '{handle}': {e}")
                continue
    
    print(f"No collection found for handles: {candidate_handles}")
    return []


async def _fetch_peer_pdps(peer_products: List[Dict[str, Any]]) -> List[StructuredPDP]:
    """Fetch and structure peer product data in parallel."""
    async def fetch_and_structure(product_data: Dict[str, Any]) -> Optional[StructuredPDP]:
        try:
            handle = product_data.get('handle')
            if not handle:
                return None
                
            url = f"https://healf.com/products/{handle}"
            
            # Fetch raw product data
            raw_product = await fetch_product_data(url)
            
            # Structure the PDP
            structured = structure_pdp(raw_product, url)
            
            return structured
            
        except (ProductNotFoundError, NavigationError) as e:
            print(f"Could not fetch peer product {product_data.get('handle')}: {e}")
            return None
        except Exception as e:
            print(f"Error processing peer product {product_data.get('handle')}: {e}")
            return None
    
    # Fetch all peers in parallel
    tasks = [fetch_and_structure(product) for product in peer_products]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # Filter out None results and exceptions
    peer_pdps = []
    for result in results:
        if isinstance(result, StructuredPDP):
            peer_pdps.append(result)
        elif isinstance(result, Exception):
            print(f"Exception in peer fetch: {result}")
    
    return peer_pdps


def _compute_aggregate_stats(peer_pdps: List[StructuredPDP]) -> Dict[str, Any]:
    """Compute aggregate statistics across peer products."""
    if not peer_pdps:
        return {}
    
    # Description length stats
    description_lengths = []
    for peer in peer_pdps:
        if peer.description_text:
            word_count = len(peer.description_text.split())
            description_lengths.append(word_count)
    
    # Editorial presence
    editorial_count = sum(1 for peer in peer_pdps if peer.why_healf_editorial is not None)
    
    # Ingredients presence  
    ingredients_count = sum(1 for peer in peer_pdps if peer.ingredients_by_variant)
    
    # Image stats
    image_counts = [peer.image_count for peer in peer_pdps if peer.image_count is not None]
    
    # Review stats
    review_counts = [peer.review_count for peer in peer_pdps if peer.review_count is not None]
    review_ratings = [peer.review_rating for peer in peer_pdps if peer.review_rating is not None]
    
    # Key benefits presence
    benefits_count = sum(1 for peer in peer_pdps if peer.key_benefits)
    
    # Usage instructions presence
    usage_count = sum(1 for peer in peer_pdps if peer.suggested_use is not None)
    
    return {
        "avg_description_words": int(sum(description_lengths) / len(description_lengths)) if description_lengths else 0,
        "editorial_section_prevalence": editorial_count / len(peer_pdps),
        "ingredients_section_prevalence": ingredients_count / len(peer_pdps),
        "avg_image_count": sum(image_counts) / len(image_counts) if image_counts else 0,
        "avg_review_count": sum(review_counts) / len(review_counts) if review_counts else None,
        "avg_review_rating": sum(review_ratings) / len(review_ratings) if review_ratings else None,
        "key_benefits_prevalence": benefits_count / len(peer_pdps),
        "usage_instructions_prevalence": usage_count / len(peer_pdps),
        "peer_count": len(peer_pdps)
    }


def _analyze_field_presence(current_pdp: StructuredPDP, peer_pdps: List[StructuredPDP]) -> Dict[str, List[str]]:
    """Analyze which fields are present across peers vs current product."""
    if not peer_pdps:
        return {"present_in_all": [], "missing_in_current": []}
    
    # Define key fields to check
    fields_to_check = [
        "description_text",
        "key_benefits", 
        "why_healf_editorial",
        "ingredients_by_variant",
        "suggested_use"
    ]
    
    # Check presence in all peers
    present_in_all_peers = []
    for field in fields_to_check:
        peer_has_field = []
        for peer in peer_pdps:
            field_value = getattr(peer, field, None)
            # Consider field present if it exists and is not empty
            has_field = field_value is not None and field_value != "" and field_value != [] and field_value != {}
            peer_has_field.append(has_field)
        
        # If all peers have this field
        if all(peer_has_field):
            present_in_all_peers.append(field)
    
    # Check what current product is missing vs peers
    missing_in_current = []
    for field in present_in_all_peers:
        current_value = getattr(current_pdp, field, None)
        has_field = current_value is not None and current_value != "" and current_value != [] and current_value != {}
        
        if not has_field:
            missing_in_current.append(field)
    
    return {
        "present_in_all": present_in_all_peers,
        "missing_in_current": missing_in_current
    }


def _extract_handle_from_url(url: str) -> Optional[str]:
    """Extract product handle from Healf URL."""
    try:
        # Extract handle from URL like https://healf.com/products/handle
        parts = url.strip('/').split('/')
        if 'products' in parts:
            products_index = parts.index('products')
            if products_index + 1 < len(parts):
                handle = parts[products_index + 1]
                # Remove query parameters
                return handle.split('?')[0]
        return None
    except Exception:
        return None


def _empty_peer_context(collection_handle: str, reason: str) -> dict:
    """Return empty peer context with explanation."""
    return {
        "collection_handle": collection_handle,
        "peer_count": 0,
        "peers_summary": [],
        "aggregate": {},
        "fields_present_in_all_peers": [],
        "fields_missing_in_current_vs_peers": [],
        "note": reason
    }


# Legacy class for backward compatibility
class PeerAnalyzer:
    """Legacy peer analyzer - use compare_to_category_peers function for new code."""
    
    def __init__(self, healf_catalog_path: Optional[str] = None):
        """Initialize analyzer with configuration."""
        pass
        
    async def find_similar_products(self, target_product: Any, limit: int = 5) -> List[Any]:
        """Legacy method - use compare_to_category_peers for new implementations."""
        pass
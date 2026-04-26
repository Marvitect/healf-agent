"""Web navigation and page loading tools.

Handles the navigation to Healf product pages, including:
- URL validation and normalisation
- JSON-LD product extraction from the rendered page
- Robust error handling
"""

import asyncio
import re
import json
from typing import Dict, Any, List, Optional
from urllib.parse import urlparse, parse_qs, urlencode
import httpx
from bs4 import BeautifulSoup

from ..schemas import RawShopifyProduct


# Browser User-Agent. healf.com is a custom Next.js App Router frontend over
# Shopify and does not expose /products/{handle}.json. We must look like a
# real browser to fetch the rendered product page reliably.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


class NavigationError(Exception):
    """Base exception for navigation errors."""
    pass


class InvalidDomainError(NavigationError):
    """Raised when URL is not from healf.com domain."""
    pass


class HandleExtractionError(NavigationError):
    """Raised when product handle cannot be extracted from URL."""
    pass


class ProductNotFoundError(NavigationError):
    """Raised when product is not found (404 on both JSON and HTML)."""
    pass


class FetchTimeoutError(NavigationError):
    """Raised when request times out."""
    pass


async def fetch_product_data(url: str) -> RawShopifyProduct:
    """Fetch product data from a Healf URL via JSON-LD extraction.

    healf.com is a custom Next.js (App Router) frontend over Shopify. It does
    not expose /products/{handle}.json and does not embed __NEXT_DATA__. The
    stable extraction surface is the schema.org JSON-LD Product block in the
    rendered page (required for Google product cards).

    Fields available from JSON-LD: title, vendor, short description, primary
    image, price, availability, review count, average rating. Richer fields
    (long-form description, key benefits, ingredients, variants) are not in
    the JSON-LD payload and are scoped for a later iteration.

    Args:
        url: Healf product URL in any supported format

    Returns:
        RawShopifyProduct populated from JSON-LD. review_count and
        review_rating are attached as extra fields (RawShopifyProduct uses
        ConfigDict(extra="allow")).

    Raises:
        InvalidDomainError: If URL is not from healf.com
        HandleExtractionError: If product handle cannot be extracted
        ProductNotFoundError: If page is 404 or has no Product JSON-LD
        FetchTimeoutError: If request times out

    Example:
        >>> product = await fetch_product_data("https://healf.com/products/lmnt-electrolytes")
        >>> print(product.title)
        "LMNT Electrolyte Drink Mix"
    """
    handle = _extract_product_handle(url)
    page_url = f"https://healf.com/products/{handle}"

    async with httpx.AsyncClient() as client:
        return await _fetch_from_jsonld(client, page_url, handle)


def _extract_product_handle(url: str) -> str:
    """Extract product handle from Healf URL.
    
    Handles these URL formats:
    - https://healf.com/products/{handle}
    - https://healf.com/en-uk/products/{handle}  
    - https://healf.com/products/{handle}?variant=123&selling_plan=456
    """
    parsed = urlparse(url.lower())
    
    # Validate domain
    if parsed.netloc != 'healf.com':
        raise InvalidDomainError(f"Invalid domain: {parsed.netloc}. Must be healf.com")
    
    # Extract path parts
    path_parts = [part for part in parsed.path.split('/') if part]
    
    # Find products in path
    try:
        products_index = path_parts.index('products')
    except ValueError:
        raise HandleExtractionError(f"No 'products' segment found in URL: {url}")
    
    # Handle should be the segment after 'products'
    if products_index + 1 >= len(path_parts):
        raise HandleExtractionError(f"No product handle found after 'products' in URL: {url}")
    
    handle = path_parts[products_index + 1]
    
    if not handle or not _is_valid_handle(handle):
        raise HandleExtractionError(f"Invalid product handle: {handle}")
    
    return handle


def _is_valid_handle(handle: str) -> bool:
    """Check if handle looks like a valid Shopify product handle."""
    # Shopify handles are typically lowercase, hyphenated strings
    return bool(re.match(r'^[a-z0-9-]+$', handle)) and len(handle) > 0


async def _fetch_from_jsonld(
    client: httpx.AsyncClient,
    page_url: str,
    handle: str,
) -> RawShopifyProduct:
    """Fetch the rendered product page and extract its Product JSON-LD."""
    try:
        response = await client.get(
            page_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,*/*",
            },
            timeout=10.0,
            follow_redirects=True,
        )
    except httpx.TimeoutException:
        raise FetchTimeoutError(f"Timeout fetching {page_url}")

    if response.status_code == 404:
        raise ProductNotFoundError(f"Product not found at {page_url}")
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    scripts = soup.find_all("script", type="application/ld+json")
    if not scripts:
        raise ProductNotFoundError(f"No JSON-LD script tags found on {page_url}")

    product_node = _find_product_node(scripts)
    if product_node is None:
        raise ProductNotFoundError(f"No Product JSON-LD found on {page_url}")

    return _build_raw_product_from_jsonld(product_node, handle)


def _find_product_node(scripts) -> Optional[Dict[str, Any]]:
    """Return the first JSON-LD node whose @type is Product."""
    for script in scripts:
        text = script.get_text(strip=True)
        if not text:
            continue
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            continue
        node = _select_product_node(data)
        if node is not None:
            return node
    return None


def _select_product_node(data: Any) -> Optional[Dict[str, Any]]:
    """Walk a JSON-LD payload (single node, list, or @graph) for a Product."""
    if isinstance(data, dict):
        if data.get("@type") == "Product":
            return data
        graph = data.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                node = _select_product_node(item)
                if node is not None:
                    return node
    elif isinstance(data, list):
        for item in data:
            node = _select_product_node(item)
            if node is not None:
                return node
    return None


def _build_raw_product_from_jsonld(
    node: Dict[str, Any], handle: str
) -> RawShopifyProduct:
    """Map a Product JSON-LD node into the RawShopifyProduct shape."""
    name = (node.get("name") or "").strip() or handle

    description = node.get("description") or ""
    if description.lstrip().startswith("<"):
        body_html = description
    elif description:
        body_html = f"<p>{description}</p>"
    else:
        body_html = ""

    brand = node.get("brand") or {}
    if isinstance(brand, list) and brand:
        brand = brand[0]
    if isinstance(brand, dict):
        vendor = (brand.get("name") or "").strip()
    elif isinstance(brand, str):
        vendor = brand.strip()
    else:
        vendor = ""

    product_type_raw = node.get("category") or ""
    if isinstance(product_type_raw, list):
        product_type_raw = product_type_raw[0] if product_type_raw else ""
    product_type = str(product_type_raw) if product_type_raw else ""

    offers = node.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict):
        offers = {}
    price = str(offers.get("price") or "0.00")
    availability_str = str(offers.get("availability") or "")
    available = availability_str.endswith("InStock")
    sku_value = node.get("sku") or offers.get("sku") or ""

    variants: List[Dict[str, Any]] = [
        {
            "id": 0,
            "title": "Default",
            "price": price,
            "sku": str(sku_value),
            "available": available,
            "position": 1,
        }
    ]

    image_field = node.get("image")
    images: List[Dict[str, Any]] = []
    if isinstance(image_field, str):
        images = [{"src": image_field, "position": 1}]
    elif isinstance(image_field, list):
        for i, item in enumerate(image_field, start=1):
            if isinstance(item, str):
                images.append({"src": item, "position": i})
            elif isinstance(item, dict):
                src = item.get("url") or item.get("contentUrl")
                if src:
                    images.append({"src": src, "position": i})

    reviews = node.get("review") or []
    if isinstance(reviews, dict):
        reviews = [reviews]
    elif not isinstance(reviews, list):
        reviews = []
    review_count = len(reviews)

    aggregate_rating = node.get("aggregateRating") or {}
    if not isinstance(aggregate_rating, dict):
        aggregate_rating = {}
    rating_value = aggregate_rating.get("ratingValue")
    review_rating: Optional[float] = None
    if rating_value is not None:
        try:
            review_rating = float(rating_value)
        except (TypeError, ValueError):
            review_rating = None
    if review_rating is None and reviews:
        per_review: List[float] = []
        for review in reviews:
            if not isinstance(review, dict):
                continue
            rating_obj = review.get("reviewRating") or {}
            if not isinstance(rating_obj, dict):
                continue
            value = rating_obj.get("ratingValue")
            if value is None:
                continue
            try:
                per_review.append(float(value))
            except (TypeError, ValueError):
                continue
        if per_review:
            review_rating = sum(per_review) / len(per_review)

    return RawShopifyProduct(
        id=0,
        title=name,
        handle=handle,
        vendor=vendor,
        product_type=product_type,
        tags=[],
        body_html=body_html,
        variants=variants,
        images=images,
        options=[],
        review_count=review_count,
        review_rating=review_rating,
    )


# Legacy class for backward compatibility
class HealfNavigator:
    """Legacy navigator class - use fetch_product_data function for new code."""
    
    def __init__(self, timeout: int = 30, max_retries: int = 3):
        """Initialize navigator with configuration."""
        self.timeout = timeout
        self.max_retries = max_retries
        
    async def load_product_page(self, url: str) -> Dict[str, Any]:
        """Load a Healf product page and return raw content."""
        product = await fetch_product_data(url)
        return product.model_dump()
        
    def validate_healf_url(self, url: str) -> bool:
        """Validate that URL is from Healf domain and is a product page."""
        try:
            _extract_product_handle(url)
            return True
        except (InvalidDomainError, HandleExtractionError):
            return False
"""Streamlit chat interface for the Healf product intelligence agent."""

import streamlit as st
import requests
import json


def main():
    """Main Streamlit application."""
    st.set_page_config(
        page_title="Healf Product Intelligence",
        page_icon="🌿",
        layout="wide"
    )
    
    # Header
    st.title("🌿 Healf Product Intelligence")
    st.subheader("Ask questions about products on the Healf UK marketplace")
    st.markdown("Enter a product URL and chat with our AI agent to get detailed insights, comparisons, and analysis.")
    
    # Initialize session state
    if 'messages' not in st.session_state:
        st.session_state.messages = []
    if 'product_url' not in st.session_state:
        st.session_state.product_url = ""
    
    # URL input (persistent)
    product_url = st.text_input(
        "Product URL",
        value=st.session_state.product_url,
        placeholder="https://healf.com/products/...",
        help="Enter a Healf product URL to analyze",
        key="url_input"
    )
    
    # Update session state when URL changes
    if product_url != st.session_state.product_url:
        st.session_state.product_url = product_url
    
    # Chat interface
    st.markdown("---")
    
    # Display chat history
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            
            # Show tool trace for assistant messages
            if message["role"] == "assistant" and "trace" in message:
                with st.expander("Show reasoning"):
                    display_trace(message["trace"])
    
    # Chat input
    if prompt := st.chat_input("Ask about this product..."):
        # Validate URL
        if not st.session_state.product_url:
            st.error("Please enter a product URL first.")
            return
        
        if not st.session_state.product_url.startswith(('http://', 'https://')):
            st.error("Please enter a valid URL starting with http:// or https://")
            return
        
        if 'healf.com' not in st.session_state.product_url:
            st.error("Please enter a Healf product URL (must contain 'healf.com')")
            return
        
        # Add user message to chat
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        
        # Get agent response
        with st.chat_message("assistant"):
            with st.spinner("Analyzing product..."):
                try:
                    response = call_agent_api(st.session_state.product_url, prompt)
                    
                    # Display answer
                    st.markdown(response["answer"])
                    
                    # Add to message history with trace
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": response["answer"],
                        "trace": response.get("trace", [])
                    })
                    
                    # Show tool trace
                    if response.get("trace"):
                        with st.expander("Show reasoning"):
                            display_trace(response["trace"])
                    
                    # Show token usage if available
                    if response.get("tokens_used"):
                        st.caption(f"Tokens used: {response['tokens_used']}")
                
                except requests.exceptions.ConnectionError:
                    error_msg = "Unable to connect to the agent API. Please make sure the FastAPI server is running on http://localhost:8000"
                    st.error(error_msg)
                    st.session_state.messages.append({
                        "role": "assistant", 
                        "content": f"❌ {error_msg}"
                    })
                
                except requests.exceptions.RequestException as e:
                    error_msg = f"API request failed: {str(e)}"
                    st.error(error_msg)
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": f"❌ {error_msg}"
                    })
                
                except Exception as e:
                    error_msg = f"Unexpected error: {str(e)}"
                    st.error(error_msg)
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": f"❌ {error_msg}"
                    })


def call_agent_api(url: str, question: str) -> dict:
    """Call the FastAPI agent endpoint."""
    response = requests.post(
        "http://localhost:8000/chat",
        json={"url": url, "question": question},
        timeout=120  # 2 minute timeout for complex queries
    )
    
    if response.status_code == 400:
        error_detail = response.json().get("detail", "Bad request")
        raise ValueError(f"Invalid request: {error_detail}")
    
    elif response.status_code == 500:
        error_detail = response.json().get("detail", "Server error")
        raise Exception(f"Server error: {error_detail}")
    
    response.raise_for_status()
    return response.json()


def display_trace(trace: list):
    """Display tool execution trace in a clean format."""
    if not trace:
        st.write("No trace available")
        return
    
    st.write(f"**Executed {len(trace)} tools:**")
    
    for i, entry in enumerate(trace, 1):
        tool_name = entry.get("name", "unknown")
        duration_ms = entry.get("duration_ms", 0)
        summary = entry.get("summary", "No summary")
        
        # Create a small code block for each tool
        st.code(
            f"{i}. {tool_name} ({duration_ms}ms)\n   {summary}",
            language=None
        )


if __name__ == "__main__":
    main()
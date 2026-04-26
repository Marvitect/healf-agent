"""Command-line interface for the Healf product intelligence agent.

Provides a simple CLI for testing product queries with optional trace output.
Usage: python -m healf_agent.cli <url> "<question>"
"""

import asyncio
import os
import sys
from typing import Optional
import click
from dotenv import load_dotenv

from .orchestrator import run_agent


@click.command()
@click.argument('url')
@click.argument('question')
@click.option(
    '--trace', 
    is_flag=True, 
    help='Show detailed trace of tool executions'
)
@click.option(
    '--format',
    'output_format',
    default='text',
    type=click.Choice(['text', 'json']),
    help='Output format (text or json)'
)
def main(url: str, question: str, trace: bool, output_format: str):
    """Healf Product Intelligence Agent CLI.
    
    Analyze Healf products and answer questions about them.
    
    Examples:
        python -m healf_agent.cli "https://healf.com/products/lmnt" "Is this vegan?"
        python -m healf_agent.cli "https://healf.com/products/lmnt" "How does this compare to peers?" --trace
    """
    # Load environment variables
    load_dotenv()
    
    async def run_query():
        try:
            # Check for API key
            if not os.getenv("ANTHROPIC_API_KEY"):
                click.echo(
                    "Error: ANTHROPIC_API_KEY environment variable not set.\n"
                    "Please add your Anthropic API key to a .env file or set the environment variable.",
                    err=True
                )
                sys.exit(1)
            
            # Validate URL
            if not url.startswith(('http://', 'https://')):
                click.echo(f"Error: Invalid URL format: {url}", err=True)
                sys.exit(1)
            
            if 'healf.com' not in url:
                click.echo(f"Error: URL must be from healf.com domain: {url}", err=True)
                sys.exit(1)
            
            # Run the agent
            click.echo("Analyzing product...", err=True)
            response = await run_agent(url, question)
            
            if output_format == 'json':
                # Output JSON format
                import json
                output = {
                    "answer": response.answer,
                    "trace": [entry.model_dump() for entry in response.trace],
                    "tokens_used": response.tokens_used
                }
                click.echo(json.dumps(output, indent=2))
            else:
                # Output text format
                click.echo("\n" + "="*60)
                click.echo("ANSWER:")
                click.echo("="*60)
                click.echo(response.answer)
                
                if trace and response.trace:
                    click.echo("\n" + "="*60)
                    click.echo("EXECUTION TRACE:")
                    click.echo("="*60)
                    
                    for i, entry in enumerate(response.trace, 1):
                        click.echo(f"\n{i}. {entry.name} ({entry.duration_ms}ms)")
                        click.echo(f"   Summary: {entry.summary}")
                        if entry.args:
                            click.echo(f"   Args: {_format_args(entry.args)}")
                
                if response.tokens_used:
                    click.echo(f"\nTokens used: {response.tokens_used}")
        
        except KeyboardInterrupt:
            click.echo("\nOperation cancelled.", err=True)
            sys.exit(1)
        
        except ValueError as e:
            click.echo(f"Error: {str(e)}", err=True)
            sys.exit(1)
        
        except Exception as e:
            click.echo(f"Unexpected error: {str(e)}", err=True)
            click.echo("Please check your API key and network connection.", err=True)
            sys.exit(1)
    
    # Run the async function
    try:
        asyncio.run(run_query())
    except KeyboardInterrupt:
        click.echo("\nOperation cancelled.", err=True)
        sys.exit(1)


def _format_args(args: dict) -> str:
    """Format tool arguments for display."""
    formatted_parts = []
    for key, value in args.items():
        if isinstance(value, str) and len(value) > 50:
            # Truncate long strings
            formatted_parts.append(f"{key}='{value[:47]}...'")
        elif isinstance(value, dict):
            # Summarize dict objects
            formatted_parts.append(f"{key}={{...}}")
        else:
            formatted_parts.append(f"{key}={value}")
    return ", ".join(formatted_parts)


if __name__ == "__main__":
    main()
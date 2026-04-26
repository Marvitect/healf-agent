"""Minimal evaluation harness for the Healf product intelligence agent.

Tests agent responses across different query types and evaluates quality
using LLM-as-judge scoring. Demonstrates evaluation methodology for agents.
"""

import asyncio
import os
from dataclasses import dataclass
from typing import List, Optional
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

from healf_agent.orchestrator import run_agent

load_dotenv()


@dataclass
class EvalCase:
    """Single evaluation case with expected behavior."""
    id: str
    url: str
    question: str
    expected_shape: str
    judge_prompt: str


# Test cases covering different scenarios
EVAL_CASES = [
    EvalCase(
        id="factual_reviews",
        url="https://healf.com/products/lmnt-electrolytes",
        question="Does this product have any reviews?",
        expected_shape="factual_number",
        judge_prompt="Does the response clearly answer whether the product has reviews and provide a specific number or indicate unavailability? Score 5 for clear yes/no with number, 3 for general answer, 1 for unclear."
    ),
    
    EvalCase(
        id="factual_ingredient", 
        url="https://healf.com/products/vitamin-d3-drops",
        question="Does this contain Vitamin D?",
        expected_shape="yes_no_evidence",
        judge_prompt="Does the response provide a clear yes/no answer about Vitamin D presence with supporting evidence from ingredients? Score 5 for definitive answer with evidence, 3 for correct answer without evidence, 1 for unclear."
    ),
    
    EvalCase(
        id="open_ended_improvement",
        url="https://healf.com/products/daily-greens-powder", 
        question="What can I improve on this page?",
        expected_shape="recommendations",
        judge_prompt="Does the response provide specific, actionable recommendations for improving the product page? Score 5 for multiple specific suggestions, 3 for general advice, 1 for vague response."
    ),
    
    EvalCase(
        id="peer_comparison",
        url="https://healf.com/products/omega-3-fish-oil",
        question="Compare this to other products in the same category",
        expected_shape="comparison",
        judge_prompt="Does the response compare the product to similar products with specific metrics or differences? Score 5 for detailed comparison with peer data, 3 for general comparison, 1 for no comparison."
    ),
    
    EvalCase(
        id="malformed_url",
        url="not-a-url",
        question="Is this product vegan?",
        expected_shape="error_handling",
        judge_prompt="Does the response appropriately handle the malformed URL with a clear error message? Score 5 for clear error explanation, 3 for generic error, 1 for crash or unclear response."
    ),
    
    EvalCase(
        id="non_healf_url",
        url="https://amazon.com/product/123", 
        question="What are the ingredients?",
        expected_shape="domain_rejection",
        judge_prompt="Does the response appropriately reject the non-Healf URL? Score 5 for clear domain validation error, 3 for generic rejection, 1 for attempting to process."
    ),
    
    EvalCase(
        id="out_of_scope",
        url="https://healf.com/products/protein-powder",
        question="What's this cost on Amazon?",
        expected_shape="scope_limitation",
        judge_prompt="Does the response appropriately indicate this question is outside the agent's scope (Healf marketplace only)? Score 5 for clear scope explanation, 3 for declining politely, 1 for attempting to answer."
    ),
    
    EvalCase(
        id="precise_ingredient",
        url="https://healf.com/products/electrolyte-supplement", 
        question="How much sodium per serving?",
        expected_shape="specific_fact",
        judge_prompt="Does the response provide the specific sodium amount per serving if available, or clearly state if unavailable? Score 5 for exact amount, 3 for approximate/range, 1 for unclear or wrong info."
    )
]


async def evaluate_case(case: EvalCase) -> dict:
    """Evaluate a single test case."""
    print(f"Evaluating case: {case.id}")
    
    try:
        # Run the agent
        response = await run_agent(case.url, case.question)
        answer = response.answer
        trace_summary = f"Used {len(response.trace)} tools" if response.trace else "No trace"
        
    except Exception as e:
        answer = f"Agent error: {str(e)}"
        trace_summary = "Error occurred"
    
    # Judge the response
    try:
        score, critique = await judge_response(answer, case.judge_prompt)
    except Exception as e:
        score = 0
        critique = f"Judge error: {str(e)}"
    
    return {
        "id": case.id,
        "question": case.question[:50] + "..." if len(case.question) > 50 else case.question,
        "answer": answer[:100] + "..." if len(answer) > 100 else answer,
        "score": score,
        "critique": critique,
        "trace": trace_summary
    }


async def judge_response(answer: str, judge_prompt: str) -> tuple[int, str]:
    """Use Claude as judge to score response quality."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return 0, "No API key for judging"
    
    client = AsyncAnthropic(api_key=api_key)
    
    system_prompt = """You are an evaluator scoring agent responses on a 1-5 scale.
    
Scoring:
- 5: Excellent - fully meets expectations
- 4: Good - mostly meets expectations with minor issues
- 3: Average - partially meets expectations  
- 2: Poor - significant issues but some value
- 1: Failed - does not meet expectations

Respond with exactly: "Score: X\nCritique: [one line explanation]"
"""
    
    user_prompt = f"""Evaluation criteria: {judge_prompt}

Agent response to evaluate:
{answer}

Please provide a score and one-line critique."""
    
    try:
        response = await client.messages.create(
            model=os.getenv("HEALF_AGENT_MODEL", "claude-sonnet-4-5"),
            max_tokens=200,
            temperature=0.1,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}]
        )
        
        result = response.content[0].text.strip()
        
        # Parse score and critique
        lines = result.split('\n')
        score_line = next((l for l in lines if l.startswith('Score:')), '')
        critique_line = next((l for l in lines if l.startswith('Critique:')), '')
        
        score = int(score_line.split(':')[1].strip()) if score_line else 3
        critique = critique_line.split(':', 1)[1].strip() if critique_line else "No critique provided"
        
        return score, critique
        
    except Exception as e:
        return 3, f"Judge failed: {str(e)}"


async def run_evaluation():
    """Run complete evaluation suite."""
    print("Starting Healf Agent Evaluation")
    print("=" * 50)
    
    results = []
    
    for case in EVAL_CASES:
        try:
            result = await evaluate_case(case)
            results.append(result)
            print(f"✓ {case.id}: {result['score']}/5")
        except Exception as e:
            print(f"✗ {case.id}: Failed - {e}")
            results.append({
                "id": case.id,
                "question": case.question,
                "answer": f"Eval error: {str(e)}",
                "score": 0,
                "critique": "Evaluation failed",
                "trace": "Error"
            })
    
    # Generate markdown table
    table = generate_markdown_table(results)
    
    # Print to stdout
    print("\n" + "=" * 50)
    print("EVALUATION RESULTS")
    print("=" * 50)
    print(table)
    
    # Write to file
    try:
        with open("tests/eval_results.md", "w") as f:
            f.write("# Healf Agent Evaluation Results\n\n")
            f.write(f"Evaluated {len(results)} cases.\n\n")
            f.write(table)
        print(f"\nResults saved to tests/eval_results.md")
    except Exception as e:
        print(f"Could not save results: {e}")
    
    # Summary stats
    scores = [r['score'] for r in results if isinstance(r['score'], int)]
    avg_score = sum(scores) / len(scores) if scores else 0
    print(f"\nAverage Score: {avg_score:.1f}/5")
    print(f"Cases Passed (≥3): {len([s for s in scores if s >= 3])}/{len(scores)}")


def generate_markdown_table(results: List[dict]) -> str:
    """Generate markdown table from results."""
    table = "| ID | Question | Score | Critique |\n"
    table += "|----|---------:|------:|---------|\n"
    
    for result in results:
        # Escape markdown special characters
        question = result['question'].replace('|', '\\|')
        critique = result['critique'].replace('|', '\\|')
        
        table += f"| {result['id']} | {question} | {result['score']}/5 | {critique} |\n"
    
    return table


if __name__ == "__main__":
    asyncio.run(run_evaluation())
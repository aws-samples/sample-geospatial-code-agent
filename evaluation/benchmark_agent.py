import solution_user_agent  # noqa: F401 - registers the AWS Solutions user-agent hook; import first
import json
import statistics
import time
from collections import defaultdict
from datetime import datetime

from joblib import Parallel, delayed
from joblib_progress import joblib_progress

from agent_client import AgentClient
from evaluation import TESTS_JSON, CREDENTIALS_JSON, RESULTS_DIR, FAILED_THRESHOLD
from llm_as_a_judge import Agent_Evaluator


CREDENTIALS = json.loads(open(CREDENTIALS_JSON).read())
PARALLEL_JOBS = 5


def run_test(test, model_id=None, run=0):
    """Run a single test, returning the score together with the latency and cost of the agent."""
    start = time.time()
    error = None
    response_text, metrics = "", {}
    try:
        agent = AgentClient(CREDENTIALS['username'], CREDENTIALS['password'])
        response = agent.get_response(
            test['question'], test['aoi'],
            debug_img_folder=f"{(model_id or 'default').split('.')[-1]}/{test['use-case'].replace(' ', '_')}_{test['id']}_{run}",
            model_id=model_id)
        response_text = response.response_text or ""
        metrics = response.agent_metrics or {}
    except Exception as e:  # a crashed run counts as a failed test, without stopping the benchmark
        error = f"{type(e).__name__}: {e}"
    latency = time.time() - start
    print(f"[{model_id}] {test['id']} done in {latency:.0f}s" + (f" ({error})" if error else ""), flush=True)

    if response_text:
        eval_response = Agent_Evaluator().evaluate(test['question'], test['answer'], response_text)
    else:
        eval_response = {"score": 0, "rationale": error or "The agent returned no answer."}

    return {
        "test": test,
        "run": run,
        "response": response_text,
        "score": eval_response['score'],
        "rationale": eval_response['rationale'],
        "latency": latency,
        "cost": metrics.get('on_demand_cost', 0),
        "cycles": metrics.get('total_cycles', 0),
        "error": error,
    }


def load_tests(use_case=None, test_ids=None):
    tests = []
    for test in json.load(open(TESTS_JSON)):
        if not test['answer'] or not test['aoi'] or not test['question'] :
            continue

        if use_case and test['use-case'] != use_case:
            continue

        if test_ids and test['id'] not in test_ids:
            continue

        tests.append(test)
    return tests


def average_runs(processed):
    """Average the score, latency and cost of the runs of each test."""
    by_test = defaultdict(list)
    for result in processed:
        by_test[result['test']['id']].append(result)
    return [{
        'test': runs[0]['test'],
        'runs': len(runs),
        'score': statistics.mean(r['score'] for r in runs),
        'latency': statistics.mean(r['latency'] for r in runs),
        'cost': statistics.mean(r['cost'] for r in runs),
    } for runs in by_test.values()]


def summarize(processed):
    """Aggregate the results of one model: macro score by use case, latency and cost.

    Latency and cost are averaged over every run; scores are first averaged over the runs of each test.
    """
    latencies = [r['latency'] for r in processed]
    costs = [r['cost'] for r in processed]
    processed = average_runs(processed)

    by_use_case = defaultdict(list)
    for result in processed:
        by_use_case[result['test']['use-case']].append(result)

    use_cases = {}
    for use_case, results in by_use_case.items():
        use_cases[use_case] = {
            'tests': len(results),
            'score': statistics.mean(r['score'] for r in results),
            'failed': [r['test']['id'] for r in results if r['score'] < FAILED_THRESHOLD],
        }

    return {
        'macro_score': statistics.mean(u['score'] for u in use_cases.values()),
        'mean_score': statistics.mean(r['score'] for r in processed),
        'passed': sum(r['score'] >= FAILED_THRESHOLD for r in processed),
        'tests': len(processed),
        'mean_latency_s': statistics.mean(latencies),
        'median_latency_s': statistics.median(latencies),
        'mean_cost_usd': statistics.mean(costs),
        'total_cost_usd': sum(costs),
        'runs': len(latencies) // len(processed),
        'use_cases': use_cases,
    }


def benchmark(tests, model_id=None, runs=1):
    jobs = [(test, run) for run in range(runs) for test in tests]
    with joblib_progress(f"Agent Benchmark ({model_id or 'default model'})", total=len(jobs)):
        processed = Parallel(n_jobs=PARALLEL_JOBS)(delayed(run_test)(test, model_id, run) for test, run in jobs)

    summary = summarize(processed)
    for use_case, result in summary['use_cases'].items():
        print(f"# {use_case} [{result['tests']} tests]")
        print(f" - Score: {result['score']:.0%}")
        if result['failed']:
            print(f" - Failed Tests: {result['failed']}")
    print(f"Overall Macro Score: {summary['macro_score']:.0%}")
    print(f"Mean latency: {summary['mean_latency_s']:.0f}s - Mean cost: ${summary['mean_cost_usd']:.3f} per test")

    RESULTS_DIR.mkdir(exist_ok=True)
    name = (model_id or 'default').split('.')[-1]
    path = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}_{name}.json"
    json.dump({'model_id': model_id, 'summary': summary, 'results': processed}, open(path, 'w'), indent=2)
    print(f"Results saved to {path}")
    return summary


def print_comparison(summaries):
    print("\n| Model | Macro score | Tests passed | Mean latency (s) | Median latency (s) | Mean cost / test (USD) |")
    print("|---|---|---|---|---|---|")
    for model_id, s in summaries.items():
        print(f"| {model_id} | {s['macro_score']:.0%} | {s['passed']}/{s['tests']} | {s['mean_latency_s']:.0f} "
              f"| {s['median_latency_s']:.0f} | ${s['mean_cost_usd']:.3f} |")


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser()
    parser.add_argument("--use_case", default=None)
    parser.add_argument("--test_id", nargs="*", default=None, help="Run only these test ids")
    parser.add_argument("--runs", type=int, default=1, help="Runs of each test, averaged to reduce the run-to-run variance")
    parser.add_argument("--model_id", nargs="*", default=None,
                        help="Agent model ids to benchmark (default: the agent default model)."
                             " Use 'all' for every model in bedrock_models.py")
    args = parser.parse_args()

    tests = load_tests(args.use_case, args.test_id)

    model_ids = args.model_id or [None]
    if model_ids == ['all']:
        import re
        from evaluation import EVALUATION_DIR
        src = (EVALUATION_DIR.parent / 'agent' / 'geospatial_agent' / 'bedrock_models.py').read_text()
        model_ids = re.findall(r"'id':\s*\"([^\"]+)\"", src)

    summaries = {m or 'default': benchmark(tests, m, args.runs) for m in model_ids}
    if len(summaries) > 1:
        print_comparison(summaries)

import argparse
import json
import math
from pathlib import Path

from checker import evaluate
from domain import PARTS
from engine import FALSE, UNKNOWN
from real_fuzzy import calculate

ROOT = Path(__file__).resolve().parent
CASES = {
    "Ryzen 5 5600 / RTX 5060": "01_fhd_yes",
    "Ryzen 7 5700G / iGPU": "06_office_igpu",
    "Core i5-12400F / RTX 5060": "15_intel_yes",
    "Ryzen 5 7600X / RTX 3070": "16_am5_yes",
    "Разные сокеты": "03_socket_no",
    "Несовместимый тип памяти": "04_ram_no",
    "Недостаточная мощность БП": "05_power_no",
}


def assess(name, case, budget, scenario):
    source = ROOT / "examples" / (case + ".json")
    facts = json.loads(source.read_text(encoding="utf-8"))["facts"]
    selection = {key: facts[key] for key in PARTS}
    checks = evaluate(selection)["checks"]
    failure = [r["label"] for r in checks if r["status"] == FALSE]
    unknown = [r["label"] for r in checks if r["status"] == UNKNOWN]
    row = {"name": name, "case": case, "selection": selection,
           "failures": failure, "unknown": unknown}
    if failure:
        return dict(row, status="incompatible")
    result = calculate(selection, budget, scenario, historical=True)
    price = result["total_rub"]
    row.update(price_rub=price, inputs=result["inputs"])
    if price > budget:
        return dict(row, status="over_budget")
    model = next(r for r in result["results"]
                 if (r["model"], r["mechanism"], r["implication"])
                 == ("multi", "truth", "mamdani"))
    return dict(row, status="conditional" if unknown else "candidate",
                score=model["centroid"])


def compare(budget, scenario):
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError("Бюджет должен быть положительным числом.")
    rows = [assess(name, case, budget, scenario) for name, case in CASES.items()]
    ranked = sorted(
        (r for r in rows if r["status"] in {"candidate", "conditional"}),
        key=lambda r: (r["status"] == "conditional", -r["score"], r["price_rub"]),
    )
    return {"budget_rub": budget, "scenario": scenario, "ranked": ranked,
            "excluded": [r for r in rows if r["status"] in
                         {"incompatible", "over_budget"}]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--budget", type=float, required=True)
    parser.add_argument("--scenario", choices=["Офис и учёба", "Игры Full HD",
                        "Игры Quad HD"], default="Игры Full HD")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = compare(args.budget, args.scenario)
    except ValueError as error:
        parser.error(str(error))
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()


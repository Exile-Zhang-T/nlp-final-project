#!/usr/bin/env python3
"""Turn a public dataset into task specs whose answers are computed, not asserted.

The dev set in `tasks.py` is a set of hand-written tasks, and it has a problem
this project keeps running into: **42 of 49 of them pass every time**, so an
experiment that toggles memory or team size cannot see anything. The tasks are
also ours, which makes "our mechanism wins on our tasks" an easy accident.

This script builds tasks from a public dataset instead, with two properties that
matter for the experiments in `research/history/研究计划.md`:

* **The answer is computed here**, from the rows actually placed in the
  workspace. There is no answer key to leak and nothing to memorise: the subset
  is sampled with a fixed seed, so its totals are not published anywhere.
* **The difficulty comes from the data's shape**, not from prose puzzles:
  multiple rows per order, a translation table, nulls, and a rule that says
  which of two plausible columns is meant.

Dataset: `olistbr/brazilian-ecommerce` (CC-BY-NC-SA-4.0). Download it first:

    python -m kaggle datasets download -d olistbr/brazilian-ecommerce \\
        -p /tmp/kaggle-cache --unzip

Then:

    python harness/make_dataset_tasks.py --data /tmp/kaggle-cache \\
        --rows 1200 --out tasks/generated/olist.json

Generated task sets are **not committed**: the dataset is 45 MB and the specs
embed it. What is committed is this generator plus the seed, which is what makes
the set reproducible.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

SEED = 42


def _read(data: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(data / f"{name}.csv", dtype=str, keep_default_na=False)


def _money(value: float) -> str:
    return f"{value:.2f}"


def _sample(data: Path, rows: int) -> dict[str, pd.DataFrame]:
    """One consistent slice of the relational dataset.

    Orders are sampled first and everything else is filtered to the orders that
    survived, so the joins still hold. Sampling any table on its own would
    produce a workspace whose three files disagree about which orders exist --
    an unsolvable task dressed up as a hard one.
    """
    orders = _read(data, "olist_orders_dataset")
    chosen = (
        orders.sample(n=min(rows, len(orders)), random_state=SEED)["order_id"]
        .tolist()
    )
    keep = set(chosen)
    items = _read(data, "olist_order_items_dataset")
    items = items[items["order_id"].isin(keep)]
    payments = _read(data, "olist_order_payments_dataset")
    payments = payments[payments["order_id"].isin(keep)]
    customers = _read(data, "olist_customers_dataset")
    kept_customers = set(orders[orders["order_id"].isin(keep)]["customer_id"])
    customers = customers[customers["customer_id"].isin(kept_customers)]
    products = _read(data, "olist_products_dataset")
    products = products[products["product_id"].isin(set(items["product_id"]))]
    categories = _read(data, "product_category_name_translation")
    return {
        "orders": orders[orders["order_id"].isin(keep)],
        "items": items,
        "payments": payments,
        "customers": customers,
        "products": products,
        "categories": categories,
    }


def _reconciliation_tasks(parts: dict[str, pd.DataFrame]) -> list[dict]:
    """Payment total vs item+freight total, per delivered order."""
    orders = parts["orders"]
    items = parts["items"]
    payments = parts["payments"]

    delivered = set(orders[orders["order_status"] == "delivered"]["order_id"])
    billed = (
        items[items["order_id"].isin(delivered)]
        .assign(amount=lambda d: d["price"].astype(float) + d["freight_value"].astype(float))
        .groupby("order_id")["amount"].sum()
        .round(2)
    )
    paid = (
        payments[payments["order_id"].isin(delivered)]
        .assign(amount=lambda d: d["payment_value"].astype(float))
        .groupby("order_id")["amount"].sum()
        .round(2)
    )
    both = billed.index.intersection(paid.index)
    diff = (billed.loc[both] - paid.loc[both]).abs()
    discrepant = diff[diff > 0.01]
    answer = (
        f"Discrepant orders: {len(discrepant)}\n"
        f"Total discrepancy: {_money(float(discrepant.sum()))}\n"
    )
    return [
        {
            "task_id": "olist-reconcile-01",
            "family": "dataset_reconciliation",
            "description": (
                "This workspace holds orders.csv, order_items.csv and "
                "payments.csv from a real e-commerce dataset.\n"
                "An order is *discrepant* when the money billed for it differs "
                "from the money collected by more than 0.01. Billed = the sum of "
                "(price + freight_value) over all of that order's item rows. "
                "Collected = the sum of payment_value over all of that order's "
                "payment rows. Only consider orders whose order_status is "
                "'delivered', and only orders that appear in both tables.\n"
                "Write answer.md with exactly these two lines:\n"
                "Discrepant orders: <integer>\n"
                "Total discrepancy: <sum of absolute differences, 2 decimals>"
            ),
            "seed_contents": {
                "orders.csv": _csv(parts["orders"]),
                "order_items.csv": _csv(parts["items"]),
                "payments.csv": _csv(parts["payments"]),
            },
            "artifacts": ("answer.md",),
            "must_contain": answer.splitlines(),
            "min_lines": 2,
        }
    ]


def _category_tasks(parts: dict[str, pd.DataFrame]) -> list[dict]:
    """Top category by item revenue, in English, for delivered orders."""
    orders = parts["orders"]
    items = parts["items"]
    products = parts["products"]
    categories = parts["categories"]

    delivered = set(orders[orders["order_status"] == "delivered"]["order_id"])
    merged = (
        items[items["order_id"].isin(delivered)]
        .merge(products[["product_id", "product_category_name"]], on="product_id", how="left")
        .merge(categories, on="product_category_name", how="left")
    )
    merged = merged[merged["product_category_name_english"].fillna("") != ""]
    totals = (
        merged.assign(price=merged["price"].astype(float))
        .groupby("product_category_name_english")["price"]
        .sum()
        .sort_values(ascending=False)
    )
    top, value = totals.index[0], float(totals.iloc[0])
    answer = f"Category: {top}\nRevenue: {_money(value)}\n"
    return [
        {
            "task_id": "olist-category-01",
            "family": "dataset_category",
            "description": (
                "This workspace holds orders.csv, order_items.csv, products.csv "
                "and product_category_translation.csv from a real e-commerce "
                "dataset.\n"
                "Revenue of a category = the sum of price over the item rows "
                "belonging to it. Freight is NOT revenue. Only count item rows "
                "whose order has order_status 'delivered'. Use the English "
                "category name, not the Portuguese one; rows whose category has "
                "no translation do not belong to any category and must be left "
                "out.\n"
                "Write answer.md with exactly these two lines:\n"
                "Category: <english category name>\n"
                "Revenue: <total, 2 decimals>"
            ),
            "seed_contents": {
                "orders.csv": _csv(parts["orders"]),
                "order_items.csv": _csv(parts["items"]),
                "products.csv": _csv(parts["products"]),
                "product_category_translation.csv": _csv(parts["categories"]),
            },
            "artifacts": ("answer.md",),
            "must_contain": answer.splitlines(),
            "min_lines": 2,
        }
    ]


def _late_delivery_tasks(parts: dict[str, pd.DataFrame]) -> list[dict]:
    """Late-delivery rate for one state, with nulls handled by rule."""
    orders = parts["orders"]
    customers = parts["customers"]
    state = "SP"

    delivered = orders[
        (orders["order_status"] == "delivered")
        & (orders["order_delivered_customer_date"] != "")
    ].copy()
    delivered = delivered.merge(customers[["customer_id", "customer_state"]], on="customer_id", how="left")
    delivered = delivered[delivered["customer_state"] == state]
    late = delivered[
        pd.to_datetime(delivered["order_delivered_customer_date"])
        > pd.to_datetime(delivered["order_estimated_delivery_date"])
    ]
    total = len(delivered)
    rate = (len(late) / total * 100) if total else 0.0
    answer = (
        f"Late deliveries: {len(late)}\n"
        f"Delivered orders: {total}\n"
        f"Late rate: {rate:.1f}%\n"
    )
    return [
        {
            "task_id": f"olist-late-{state.lower()}-01",
            "family": "dataset_delivery",
            "description": (
                "This workspace holds orders.csv and customers.csv from a real "
                "e-commerce dataset.\n"
                f"Consider only orders whose order_status is 'delivered', whose "
                f"order_delivered_customer_date is not empty, and whose customer "
                f"is in state {state}.\n"
                "An order is *late* when order_delivered_customer_date is later "
                "than order_estimated_delivery_date. Compare them as dates and "
                "times, not as strings.\n"
                "Write answer.md with exactly these three lines:\n"
                "Late deliveries: <integer>\n"
                "Delivered orders: <integer>\n"
                "Late rate: <percentage with 1 decimal, e.g. 7.5%>"
            ),
            "seed_contents": {
                "orders.csv": _csv(parts["orders"]),
                "customers.csv": _csv(parts["customers"]),
            },
            "artifacts": ("answer.md",),
            "must_contain": answer.splitlines(),
            "min_lines": 3,
        }
    ]


def _csv(frame: pd.DataFrame) -> str:
    return frame.to_csv(index=False, lineterminator="\n")


def _chained_task(parts: dict[str, pd.DataFrame]) -> dict:
    """Five steps where each one is defined in terms of the previous answer.

    This is the task shape the literature points at: failures compound
    nonlinearly with task length, and single-step competence does not predict
    end-to-end success. Three independent joins are easy for a strong model;
    a *chain* is hard for a different reason -- one wrong intermediate answer
    makes every later answer wrong, and the checks are graded, so a run that
    gets three of five right scores 0.6 rather than 0.

    It is also the cleanest instrument for the question this project is asking.
    A dependent chain rewards holding state (favours one agent); a set of
    independent facts rewards parallelism (favours a team). Building both from
    the same data keeps the difficulty comparable.
    """
    orders = parts["orders"].copy()
    items = parts["items"].copy()
    products = parts["products"]
    categories = parts["categories"]
    customers = parts["customers"]
    payments = parts["payments"]

    orders["purchased"] = pd.to_datetime(orders["order_purchase_timestamp"])
    items["price"] = items["price"].astype(float)
    items["freight_value"] = items["freight_value"].astype(float)
    payments["payment_value"] = payments["payment_value"].astype(float)

    delivered = set(orders[orders["order_status"] == "delivered"]["order_id"])
    items = items[items["order_id"].isin(delivered)]
    joined = (
        items.merge(products[["product_id", "product_category_name"]], on="product_id", how="left")
        .merge(categories, on="product_category_name", how="left")
    )
    named = joined[joined["product_category_name_english"].fillna("") != ""]

    # 1. the category with the most item revenue
    by_category = named.groupby("product_category_name_english")["price"].sum()
    category = by_category.idxmax()

    # 2. among orders containing that category, the state with the most orders
    orders_with_category = set(named[named["product_category_name_english"] == category]["order_id"])
    with_state = (
        orders[orders["order_id"].isin(orders_with_category)]
        .merge(customers[["customer_id", "customer_state"]], on="customer_id", how="left")
    )
    state = with_state["customer_state"].value_counts().idxmax()

    # 3. among those orders in that state, the seller with the most freight
    in_state = set(with_state[with_state["customer_state"] == state]["order_id"])
    seller_totals = (
        items[items["order_id"].isin(in_state)]
        .groupby("seller_id")["freight_value"].sum()
    )
    seller = seller_totals.idxmax()

    # 4. that seller's busiest month, by item rows, using the purchase date
    seller_orders = set(items[items["seller_id"] == seller]["order_id"])
    seller_months = (
        orders[orders["order_id"].isin(seller_orders)]
        .assign(month=lambda d: d["purchased"].dt.strftime("%Y-%m"))
    )
    month = seller_months["month"].value_counts().idxmax()

    # 5. money collected for that seller in that month
    seller_month_orders = set(seller_months[seller_months["month"] == month]["order_id"])
    collected = float(
        payments[payments["order_id"].isin(seller_month_orders)]["payment_value"].sum()
    )

    answer = [
        f"Category: {category}",
        f"State: {state}",
        f"Seller: {seller}",
        f"Month: {month}",
        f"Collected: {_money(collected)}",
    ]
    return {
        "task_id": "olist-chain-01",
        "family": "dataset_chain",
        "description": (
            "This workspace holds a real e-commerce dataset: orders.csv, "
            "order_items.csv, payments.csv, products.csv, customers.csv and "
            "product_category_translation.csv. Work through these five steps "
            "*in order*; each one is defined in terms of the previous answer.\n"
            "1. Category: the product category (English name) with the highest "
            "total price over item rows whose order is 'delivered'. Freight is "
            "not revenue; untranslated categories do not count.\n"
            "2. State: among the delivered orders that contain at least one item "
            "of that category, the customer_state with the most orders.\n"
            "3. Seller: among those orders in that state, the seller_id with the "
            "highest total freight_value.\n"
            "4. Month: for that seller, the busiest month by number of item "
            "rows, written as YYYY-MM, using the order purchase timestamp.\n"
            "5. Collected: the total payment_value over that seller's orders in "
            "that month, to 2 decimals.\n"
            "Write answer.md with exactly these five lines, in this order:\n"
            "Category: <name>\nState: <two-letter code>\nSeller: <seller id>\n"
            "Month: <YYYY-MM>\nCollected: <amount, 2 decimals>"
        ),
        "seed_contents": {
            "orders.csv": _csv(parts["orders"]),
            "order_items.csv": _csv(parts["items"]),
            "payments.csv": _csv(parts["payments"]),
            "products.csv": _csv(parts["products"]),
            "customers.csv": _csv(parts["customers"]),
            "product_category_translation.csv": _csv(parts["categories"]),
        },
        "artifacts": ("answer.md",),
        "must_contain": answer,
        "min_lines": 5,
    }


def _distributed_tasks(
    parts: dict[str, pd.DataFrame], shards: int = 2, structured: bool = False
) -> list[dict]:
    """The same question, with the data split so no agent can answer alone.

    This is the shape the literature says multi-agent systems are worst at:
    information distributed across agents. It is built as a map-reduce rather
    than a table split on purpose -- each shard carries *rows*, so the partial
    each agent has to publish is one number, not a table. If even this fails,
    the cause is coordination, not bandwidth.

    Two of the three tasks hold half the orders each; the third holds no data
    at all and can only add up what the other two said in the team room. The
    task set is honest about its own structure: the combiner's prompt says
    where the numbers are, and the check is the exact total.
    """
    orders = parts["orders"].copy()
    items = parts["items"].copy()
    customers = parts["customers"]
    items["price"] = items["price"].astype(float)

    delivered = set(orders[orders["order_status"] == "delivered"]["order_id"])
    orders = orders.merge(customers[["customer_id", "customer_state"]], on="customer_id", how="left")
    states = sorted(orders["customer_state"].dropna().unique())
    groups: list[set[str]] = [set() for _ in range(shards)]
    for index, state in enumerate(states):
        groups[index * shards // len(states)].add(state)

    subtotals = []
    for group in groups:
        ids = set(orders[orders["customer_state"].isin(group)]["order_id"]) & delivered
        subtotals.append(float(items[items["order_id"].isin(ids)]["price"].sum()))
    total = sum(subtotals)

    shard_files = []
    shard_items = []
    for group in groups:
        subset = orders[orders["customer_state"].isin(group)]
        shard_files.append(_csv(subset))
        keep = set(subset["order_id"])
        shard_items.append(_csv(parts["items"][parts["items"]["order_id"].isin(keep)]))

    tasks = []
    for index, (content, item_csv, subtotal) in enumerate(
        zip(shard_files, shard_items, subtotals), start=1
    ):
        tasks.append(
            {
                "task_id": f"dist-part-{index}",
                "family": "dataset_shard",
                "assignee": f"agent{index}",
                "description": (
                    f"You hold orders_shard{index}.csv and items_shard{index}.csv "
                    "-- one slice of a larger dataset. Compute the total item "
                    "revenue (sum of price, NOT freight) for the delivered "
                    "orders in your slice: orders whose order_status is "
                    "'delivered' and whose order_id appears in your orders "
                    "file.\n"
                    f"Post the number to the team with post_message, target "
                    f"'team', in exactly this form: 'shard {index} revenue: "
                    "<amount with 2 decimals>'. Then write "
                    f"part_{index}.md containing that same line."
                    + (
                        " Also publish it structurally: call task_board with "
                        'action "result" and {"revenue": "<amount>"}. Do not '
                        "name a task id -- it defaults to the one you are "
                        "holding. That field is what the combiner reads."
                        if structured
                        else ""
                    )
                ),
                "seed_contents": {
                    f"orders_shard{index}.csv": content,
                    f"items_shard{index}.csv": item_csv,
                },
                "artifacts": (f"part_{index}.md",),
                "must_contain": [f"shard {index} revenue: {_money(subtotal)}"],
                "min_lines": 1,
            }
        )

    part_ids = [task["task_id"] for task in tasks]
    tasks.append(
        {
            "task_id": "dist-total",
            "family": "dataset_shard",
            "assignee": f"agent{shards + 1}",
            "depends_on": part_ids,
            "description": (
                (
                    'Read the shared task board: call task_board with action '
                    '"list". Every shard task carries a published field, shown '
                    "as revenue=<amount>. Add all of them together -- the board "
                    "is not truncated, so every shard is there.\n"
                    if structured
                    else (
                        f"You hold no data files. {shards} teammates have just "
                        "posted their shard revenues to the team room; read the "
                        "recent team messages in your prompt and add **all** of "
                        "the shard numbers together. Do not guess and do not ask "
                        "for the files -- the numbers are already in the "
                        "conversation.\n"
                    )
                )
                + "Write answer.md with exactly one line:\n"
                f"Total revenue: <sum, 2 decimals>"
            ),
            "seed_contents": {},
            "artifacts": ("answer.md",),
            "must_contain": [f"Total revenue: {_money(total)}"],
            "min_lines": 1,
        }
    )
    return tasks


def _centralized_counterpart(parts: dict[str, pd.DataFrame]) -> dict:
    """The same question with every file in one workspace.

    This is the arm the distributed set is measured against. A lone agent with
    all the data is *strictly more capable* than any team, so the interesting
    quantity is not "who wins" but "what does forcing distribution cost".
    """
    orders = parts["orders"].copy()
    items = parts["items"].copy()
    customers = parts["customers"]
    items["price"] = items["price"].astype(float)

    delivered = set(orders[orders["order_status"] == "delivered"]["order_id"])
    joined = orders.merge(customers[["customer_id", "customer_state"]], on="customer_id", how="left")
    ids = set(joined["order_id"]) & delivered
    total = float(items[items["order_id"].isin(ids)]["price"].sum())
    return {
        "task_id": "central-total",
        "family": "dataset_shard",
        "description": (
            "This workspace holds orders.csv, customers.csv and "
            "order_items.csv. Compute the total item revenue (sum of price, "
            "NOT freight) over all delivered orders, where delivered means "
            "order_status is 'delivered'.\n"
            "Write answer.md with exactly one line:\n"
            "Total revenue: <sum, 2 decimals>"
        ),
        "seed_contents": {
            "orders.csv": _csv(parts["orders"]),
            "customers.csv": _csv(parts["customers"]),
            "order_items.csv": _csv(parts["items"]),
        },
        "artifacts": ("answer.md",),
        "must_contain": [f"Total revenue: {_money(total)}"],
        "min_lines": 1,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="unzipped dataset directory")
    parser.add_argument("--rows", type=int, default=1200, help="orders to sample")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--structured",
        action="store_true",
        help="publish shard results on the task board instead of the chat",
    )
    parser.add_argument(
        "--shards",
        type=int,
        default=2,
        help="how many shards the distributed mode splits into (agents = shards + 1)",
    )
    parser.add_argument(
        "--mode",
        choices=("single", "chained", "distributed", "centralized"),
        default="chained",
        help="which task shape to generate",
    )
    args = parser.parse_args(argv)

    parts = _sample(args.data, args.rows)
    if args.mode == "distributed":
        tasks = _distributed_tasks(parts, shards=args.shards, structured=args.structured)
    elif args.mode == "centralized":
        tasks = [_centralized_counterpart(parts)]
    elif args.mode == "chained":
        tasks = (
            _reconciliation_tasks(parts)
            + _category_tasks(parts)
            + _late_delivery_tasks(parts)
            + [_chained_task(parts)]
        )
    else:
        tasks = (
            _reconciliation_tasks(parts)
            + _category_tasks(parts)
            + _late_delivery_tasks(parts)
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"tasks": tasks}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    size = args.out.stat().st_size / 1e6
    print(f"{len(tasks)} task(s) -> {args.out} ({size:.1f} MB)")
    for task in tasks:
        print(f"  {task['task_id']:24s} expects: {' | '.join(task['must_contain'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

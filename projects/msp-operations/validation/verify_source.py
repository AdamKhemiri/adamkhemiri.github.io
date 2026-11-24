"""Recompute the case study's headline figures from the published synthetic CSVs."""

import argparse
import csv
from collections import defaultdict
from decimal import Decimal
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

CASE = Path(__file__).resolve().parents[1]
CENT = Decimal("0.01")


def records(archive, table):
    with archive.open(f"msp_source_data/{table}.csv") as source:
        with TextIOWrapper(source, encoding="utf-8-sig", newline="") as stream:
            yield from csv.DictReader(stream)


def calculate(archive):
    tickets = {
        row["TicketId"]
        for batch in ("tickets_batch_01", "tickets_batch_02")
        for row in records(archive, batch)
    }
    rates = {
        (row["ClientId"], row["AgreementId"]): (
            Decimal(row["SignedRatePerWorkstation"]), Decimal(row["ToolCostPerWorkstation"])
        )
        for row in records(archive, "agreements")
    }
    devices = defaultdict(set)
    for row in records(archive, "device_snapshots"):
        if row["IsActive"] == row["IsBillable"] == "1":
            key = (row["ClientId"], row["AgreementId"], row["SnapshotMonth"])
            devices[key].add(row["DeviceId"])

    expected_revenue = tooling = Decimal(0)
    for (client, agreement, _month), device_ids in devices.items():
        rate, tool_cost = rates[client, agreement]
        expected_revenue += len(device_ids) * rate
        tooling += len(device_ids) * tool_cost

    invoices = {}
    for row in records(archive, "invoice_lines"):
        if row["LineType"] == "Managed_Agreement":
            line = row["InvoiceLineId"]
            identity = (row["ClientId"], row["AgreementId"], row["ServiceMonth"],
                        int(row["BilledQuantity"]), Decimal(row["LineAmount"]))
            if invoices.setdefault(line, identity) != identity:
                raise ValueError(f"Conflicting copies of invoice line {line}")
    billed_revenue = sum(entry[-1] for entry in invoices.values())
    payroll = sum(Decimal(row["LoadedPayrollCost"]) for row in records(archive, "staff_payroll")
                  if row["Department"] == "Service Delivery")
    cost = payroll + tooling

    def margin(revenue):
        return ((revenue - cost) / revenue * 100).quantize(CENT)

    return {
        "Distinct tickets": len(tickets),
        "Invoiced managed revenue ($)": billed_revenue,
        "Eligible managed revenue ($)": expected_revenue,
        "Billing gap ($)": expected_revenue - billed_revenue,
        "Service payroll and tooling ($)": cost,
        "Invoiced gross margin (%)": margin(billed_revenue),
        "Corrected gross margin at fixed cost (%)": margin(expected_revenue),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path,
                        default=CASE / "data" / "msp-synthetic-source-data.zip")
    with ZipFile(parser.parse_args().archive) as archive:
        result = calculate(archive)
    reference = {
        "Distinct tickets": 28600,
        "Invoiced managed revenue ($)": Decimal("2131124"),
        "Eligible managed revenue ($)": Decimal("2159984"),
        "Billing gap ($)": Decimal("28860"),
        "Service payroll and tooling ($)": Decimal("1866718.40"),
        "Invoiced gross margin (%)": Decimal("12.41"),
        "Corrected gross margin at fixed cost (%)": Decimal("13.58"),
    }
    for name, value in result.items():
        print(f"{name}: {value:,} (published: {reference[name]:,})")
    if result != reference:
        raise SystemExit("Source figures differ from the published case study.")

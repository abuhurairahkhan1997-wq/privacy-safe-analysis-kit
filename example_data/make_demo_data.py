"""
Recreate the three FICTIONAL demo files in this folder.

Every value is generated from a fixed random seed: no real people,
customers, patients or company records are involved. NHS numbers come
only from the 999 range reserved for testing, and emails use the
reserved example.com domain.

Run from the project folder:
    python example_data/make_demo_data.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from kit_common import nhs_check_digit  # noqa: E402

FIRST = ["Alex", "Sam", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Jamie"]
LAST = ["Ashford", "Brook", "Calder", "Fenwick", "Hollis", "Marlow"]


def demo_dataset():
    """Single table of fictional sales orders with typical data problems."""
    rng = np.random.default_rng(7)
    n = 1500
    df = pd.DataFrame({
        "Order ID": [f"ORD-{i:06d}" for i in range(1, n + 1)],
        "Customer Name": [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(n)],
        "Customer Email": [f"customer{i}@example.com" for i in range(n)],
        "Order Date": (pd.Timestamp("2024-01-01")
                       + pd.to_timedelta(rng.integers(0, 540, n), unit="D")).strftime("%d/%m/%Y"),
        "Region": rng.choice(["North", "South", "East", "West", "north ", "SOUTH", "unknown"],
                             n, p=[.25, .25, .2, .2, .04, .03, .03]),
        "Product Category": rng.choice(["Hardware", "Software", "Services", "Training"], n),
        "Units": np.where(rng.random(n) < 0.06, np.nan, rng.integers(1, 20, n)),
        "Order Value": [f"£{x:,.2f}" for x in rng.lognormal(5.5, 0.9, n)],
        "Repeat Customer": rng.choice(["Yes", "No"], n),
        "Notes": [None if r < 0.7 else "Customer asked for delivery updates by email"
                  for r in rng.random(n)],
    })
    df = pd.concat([df, df.sample(25, random_state=1)]).sample(frac=1, random_state=2)
    df.to_csv(HERE / "demo_dataset.csv", index=False)


def demo_multi_table():
    """Three linked sheets (orders -> customers, products) with a title row."""
    rng = np.random.default_rng(21)
    nc, npd, no = 300, 25, 2500
    cust = pd.DataFrame({
        "Customer ID": [f"C{i:05d}" for i in range(1, nc + 1)],
        "Customer Name": [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(nc)],
        "Email": [f"customer{i}@example.com" for i in range(1, nc + 1)],
        "Region": rng.choice(["North", "South", "East", "West"], nc),
        "Signup Date": (pd.Timestamp("2022-01-01")
                        + pd.to_timedelta(rng.integers(0, 700, nc), unit="D")).strftime("%d/%m/%Y"),
    })
    cats = {"Laptop": "Computing", "Monitor": "Computing", "Desk": "Furniture",
            "Chair": "Furniture", "Notebook": "Stationery"}
    names = [f"{k} Model {i}" for i in range(1, 6) for k in cats]
    prod = pd.DataFrame({
        "Product ID": range(1, npd + 1), "Product Name": names,
        "Category": [cats[n.split()[0]] for n in names],
        "List Price": np.round(rng.uniform(5, 900, npd), 2),
    })
    customer = rng.choice(cust["Customer ID"], no)
    customer[rng.random(no) < 0.02] = "C99999"                  # orphan orders
    pid = rng.integers(1, npd + 1, no)
    qty = rng.integers(1, 8, no)
    price = prod.set_index("Product ID").loc[pid, "List Price"].values
    order_date = pd.Timestamp("2023-01-01") + pd.to_timedelta(rng.integers(0, 540, no), unit="D")
    ship_date = order_date + pd.to_timedelta(rng.integers(1, 10, no), unit="D")
    orders = pd.DataFrame({
        "Order No": [f"SO-{i:06d}" for i in range(1, no + 1)], "Customer ID": customer,
        "Product ID": pid, "Order Date": order_date.strftime("%d/%m/%Y"),
        "Ship Date": ship_date.strftime("%d/%m/%Y"), "Qty": qty, "Unit Price": price,
        "Line Total": [f"£{x:,.2f}" for x in qty * price],
        "Status": rng.choice(["Open", "Shipped", "Closed"], no),
    })
    orders.loc[rng.random(no) < 0.03, "Ship Date"] = np.nan
    orders.loc[rng.random(no) < 0.02, "Status"] = rng.choice(["shipped ", "CLOSED", "unknown"], 1)[0]
    with pd.ExcelWriter(HERE / "demo_multi_table.xlsx") as writer:
        pd.DataFrame([["Fictional sales workbook - demo only"]]).to_excel(
            writer, sheet_name="Orders", index=False, header=False)
        orders.to_excel(writer, sheet_name="Orders", index=False, startrow=2)
        cust.to_excel(writer, sheet_name="Customers", index=False)
        prod.to_excel(writer, sheet_name="Products", index=False)


def demo_healthcare():
    """Fictional hospital extract: patients -> admissions -> labs."""
    rng = np.random.default_rng(8)

    def nhs():
        while True:
            first9 = "999" + "".join(str(x) for x in rng.integers(0, 10, 6))
            check = nhs_check_digit(first9)
            if check is not None:
                return f"{first9[:3]} {first9[3:6]} {first9[6:]}{check}"

    n = 300
    age = rng.integers(18, 95, n)
    patients = pd.DataFrame({
        "Patient ID": [f"P{i:06d}" for i in range(1, n + 1)],
        "NHS Number": [nhs() for _ in range(n)],
        "Date of Birth": (pd.Timestamp("2024-01-01")
                          - pd.to_timedelta(age * 365, unit="D")).strftime("%d/%m/%Y"),
        "Age": age, "Sex": rng.choice(["M", "F", "U"], n, p=[.48, .5, .02]),
        "GP Practice": [f"Y{rng.integers(10000, 99999)}" for _ in range(n)],
        "Systolic BP": np.round(100 + age * 0.6 + rng.normal(0, 10, n)).astype(int),
        "BMI": np.where(rng.random(n) < 0.04, -999, np.round(rng.normal(27, 5, n), 1)),
    })
    na = 900
    admit = pd.Timestamp("2023-01-01") + pd.to_timedelta(rng.integers(0, 600, na), unit="D")
    admissions = pd.DataFrame({
        "Admission ID": [f"ADM{i:07d}" for i in range(1, na + 1)],
        "Patient ID": rng.choice(patients["Patient ID"], na),
        "Admission Date": admit.strftime("%d/%m/%Y"),
        "Admission Time": [f"{h:02d}:{m:02d}" for h, m in
                           zip(rng.integers(0, 24, na), rng.integers(0, 60, na))],
        "Discharge Date": (admit + pd.to_timedelta(rng.integers(0, 20, na), unit="D")).strftime("%d/%m/%Y"),
        "Primary Diagnosis": rng.choice(["I63.9", "E11.9", "J18.9", "I21.4", "N39.0", "K35.8"], na),
        "Ward": rng.choice(["Ward 1", "Ward 2", "AMU", "ICU"], na),
    })
    nl = 2000
    labs = pd.DataFrame({
        "Lab ID": [f"L{i:08d}" for i in range(1, nl + 1)],
        "Admission ID": rng.choice(admissions["Admission ID"], nl),
        "Test": rng.choice(["HbA1c", "CRP", "Creatinine"], nl),
        "Result": [(f"<{rng.choice([0.5, 5])}" if rng.random() < 0.05
                    else f"{rng.uniform(1, 150):.1f}") + " mmol/L" for _ in range(nl)],
        "Result Flag": rng.choice(["Normal", "High", "Low"], nl),
    })
    with pd.ExcelWriter(HERE / "demo_healthcare.xlsx") as writer:
        pd.DataFrame([["FICTIONAL hospital extract - NHS numbers from the 999 test range - "
                       "demo only"]]).to_excel(writer, sheet_name="Patients", index=False,
                                               header=False)
        patients.to_excel(writer, sheet_name="Patients", index=False, startrow=2)
        admissions.to_excel(writer, sheet_name="Admissions", index=False)
        labs.to_excel(writer, sheet_name="Labs", index=False)


if __name__ == "__main__":
    demo_dataset()
    demo_multi_table()
    demo_healthcare()
    print("Demo files written to", HERE)

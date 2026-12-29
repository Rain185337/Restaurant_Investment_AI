
from investment_calculator import (
    InvestmentParameters,
    validate_parameters,
    calculate_investment,
    calculate_scenarios,
    calculate_break_even,
    assess_budget,
    calculate_sensitivity,
    calculate_roi
)

from investment_calculator import (
    InvestmentParameters,
    validate_parameters,
    calculate_investment,
    calculate_scenarios
)


# 1. Create a test case
params = InvestmentParameters(

    brand_name="Example Milk Tea Brand",
    store_area=40,
    employees=4,

    franchise_fee=80000,
    monthly_rent=10000,
    deposit_months=3,
    decoration_cost_per_sqm=1500,
    equipment_cost=100000,
    initial_material_cost=15000,
    other_initial_cost=20000,

    average_salary=5000,
    daily_customers=150,
    average_order_value=18,
    material_cost_ratio=0.35,
    monthly_utilities=2500,
    monthly_other_cost=3000
)


# 2. Validate parameters
validate_parameters(params)


# 3. Calculate investment
result = calculate_investment(params)

print("\n========== INVESTMENT ANALYSIS ==========")

print("Brand:", result["brand_name"])

print(
    "Initial Investment:",
    round(result["initial_investment"]["total_initial_investment"], 2)
)

print(
    "Monthly Revenue:",
    round(result["monthly_performance"]["monthly_revenue"], 2)
)

print(
    "Monthly Operating Cost:",
    round(result["monthly_performance"]["total_monthly_cost"], 2)
)

print(
    "Monthly Net Profit:",
    round(result["monthly_performance"]["monthly_profit"], 2)
)

print(
    "Payback Period:",
    result["payback_months"]
)


# 4. Scenario analysis
scenarios = calculate_scenarios(params)

print("\n========== SCENARIO ANALYSIS ==========")

for name, data in scenarios.items():

    print(f"\n{name} Scenario")

    print("Daily Customers:", data["daily_customers"])

    print("Monthly Revenue:", round(data["monthly_revenue"], 2))

    print("Monthly Profit:", round(data["monthly_profit"], 2))

    print("Payback Months:", data["payback_months"])

# ==========================================
# 5. Advanced Investment Analysis
# ==========================================

print("\n========== ADVANCED ANALYSIS ==========")


# A. Break-even Analysis

break_even = calculate_break_even(params)

print("\n--- Break-even Analysis ---")

print(
    "Daily Break-even Customers:",
    round(break_even["break_even_daily_customers"], 2)
)

print(
    "Minimum Whole Customers:",
    break_even["break_even_daily_customers_rounded"]
)

print(
    "Break-even Monthly Revenue:",
    round(break_even["break_even_monthly_revenue"], 2)
)


# B. Budget Assessment

user_budget = 300000

budget_result = assess_budget(
    result["initial_investment"]["total_initial_investment"],
    user_budget
)

print("\n--- Budget Assessment ---")

print("User Budget:", budget_result["budget"])

print("Status:", budget_result["status"])

print(
    "Exceeded Amount:",
    budget_result["exceeded_amount"]
)


# C. ROI Analysis

roi = calculate_roi(
    result["initial_investment"]["total_initial_investment"],
    result["monthly_performance"]["monthly_profit"]
)

print("\n--- ROI Analysis ---")

print("Monthly ROI:", round(roi["monthly_roi"] * 100, 2), "%")

print("Annual ROI:", round(roi["annual_roi"] * 100, 2), "%")


# D. Sensitivity Analysis

sensitivity = calculate_sensitivity(params)

print("\n--- Sensitivity Analysis ---")

for item in sensitivity:

    print(
        f"Customers: {item['daily_customers']}, "
        f"Revenue: {item['monthly_revenue']:.2f}, "
        f"Profit: {item['monthly_profit']:.2f}, "
        f"Payback: "
        f"{round(item['payback_months'], 2) if item['payback_months'] is not None else 'N/A'}"
    )

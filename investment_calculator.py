
from dataclasses import dataclass, asdict


# ==========================================
# 1. Define investment parameters
# ==========================================

@dataclass
class InvestmentParameters:

    # Basic information
    brand_name: str
    store_area: float
    employees: int

    # Initial investment costs
    franchise_fee: float
    monthly_rent: float
    deposit_months: int
    decoration_cost_per_sqm: float
    equipment_cost: float
    initial_material_cost: float
    other_initial_cost: float

    # Monthly operating assumptions
    average_salary: float
    daily_customers: float
    average_order_value: float
    material_cost_ratio: float
    monthly_utilities: float
    monthly_other_cost: float


# ==========================================
# 2. Calculate initial investment
# ==========================================

def calculate_initial_investment(params):

    rent_deposit = (
        params.monthly_rent * params.deposit_months
    )

    decoration_cost = (
        params.store_area *
        params.decoration_cost_per_sqm
    )

    initial_investment = (
        params.franchise_fee
        + rent_deposit
        + decoration_cost
        + params.equipment_cost
        + params.initial_material_cost
        + params.other_initial_cost
    )

    return {
        "franchise_fee": params.franchise_fee,
        "rent_deposit": rent_deposit,
        "decoration_cost": decoration_cost,
        "equipment_cost": params.equipment_cost,
        "initial_material_cost": params.initial_material_cost,
        "other_initial_cost": params.other_initial_cost,
        "total_initial_investment": initial_investment
    }


# ==========================================
# 3. Calculate monthly revenue and costs
# ==========================================

def calculate_monthly_performance(
    params,
    daily_customers=None,
    material_cost_ratio=None
):

    if daily_customers is None:
        daily_customers = params.daily_customers

    if material_cost_ratio is None:
        material_cost_ratio = params.material_cost_ratio

    # Monthly revenue
    monthly_revenue = (
        daily_customers
        * params.average_order_value
        * 30
    )

    # Monthly operating costs
    labor_cost = (
        params.employees * params.average_salary
    )

    material_cost = (
        monthly_revenue * material_cost_ratio
    )

    total_monthly_cost = (
        params.monthly_rent
        + labor_cost
        + material_cost
        + params.monthly_utilities
        + params.monthly_other_cost
    )

    # Monthly net profit
    monthly_profit = (
        monthly_revenue - total_monthly_cost
    )

    # Profit margin
    profit_margin = (
        monthly_profit / monthly_revenue
        if monthly_revenue > 0 else 0
    )

    return {
        "monthly_revenue": monthly_revenue,
        "rent_cost": params.monthly_rent,
        "labor_cost": labor_cost,
        "material_cost": material_cost,
        "utilities_cost": params.monthly_utilities,
        "other_operating_cost": params.monthly_other_cost,
        "total_monthly_cost": total_monthly_cost,
        "monthly_profit": monthly_profit,
        "profit_margin": profit_margin
    }


# ==========================================
# 4. Calculate payback period
# ==========================================

def calculate_payback_period(
    initial_investment,
    monthly_profit
):

    if monthly_profit <= 0:
        return None

    return initial_investment / monthly_profit


# ==========================================
# 5. Complete investment calculation
# ==========================================

def calculate_investment(params):

    initial_result = calculate_initial_investment(params)

    monthly_result = calculate_monthly_performance(params)

    payback = calculate_payback_period(
        initial_result["total_initial_investment"],
        monthly_result["monthly_profit"]
    )

    return {
        "brand_name": params.brand_name,
        "initial_investment": initial_result,
        "monthly_performance": monthly_result,
        "payback_months": payback
    }


# ==========================================
# 6. Scenario analysis
# ==========================================

def calculate_scenarios(params):

    scenarios = {
        "Optimistic": {
            "traffic_multiplier": 1.2,
            "material_ratio_change": -0.02
        },
        "Neutral": {
            "traffic_multiplier": 1.0,
            "material_ratio_change": 0
        },
        "Pessimistic": {
            "traffic_multiplier": 0.8,
            "material_ratio_change": 0.02
        }
    }

    initial = calculate_initial_investment(params)
    initial_investment = initial["total_initial_investment"]

    results = {}

    for name, assumptions in scenarios.items():

        customers = (
            params.daily_customers
            * assumptions["traffic_multiplier"]
        )

        material_ratio = (
            params.material_cost_ratio
            + assumptions["material_ratio_change"]
        )

        # Keep material cost ratio within valid bounds
        material_ratio = max(0, min(1, material_ratio))

        performance = calculate_monthly_performance(
            params,
            daily_customers=customers,
            material_cost_ratio=material_ratio
        )

        payback = calculate_payback_period(
            initial_investment,
            performance["monthly_profit"]
        )

        results[name] = {
            "daily_customers": customers,
            **performance,
            "payback_months": payback
        }

    return results


# ==========================================
# 7. Validate input parameters
# ==========================================

def validate_parameters(params):

    non_negative_fields = [
        "store_area",
        "employees",
        "franchise_fee",
        "monthly_rent",
        "deposit_months",
        "decoration_cost_per_sqm",
        "equipment_cost",
        "initial_material_cost",
        "other_initial_cost",
        "average_salary",
        "daily_customers",
        "average_order_value",
        "monthly_utilities",
        "monthly_other_cost"
    ]

    for field in non_negative_fields:
        if getattr(params, field) < 0:
            raise ValueError(
                f"{field} cannot be negative."
            )

    if not 0 <= params.material_cost_ratio <= 1:
        raise ValueError(
            "Material cost ratio must be between 0 and 1."
        )

    if params.employees != int(params.employees):
        raise ValueError(
            "Employees must be a whole number."
        )

    return True


# ==========================================
# 8. Break-even Analysis
# ==========================================

import math

def calculate_break_even(params):

    # Fixed monthly costs
    fixed_costs = (
        params.monthly_rent
        + params.employees * params.average_salary
        + params.monthly_utilities
        + params.monthly_other_cost
    )

    # Contribution margin per customer
    contribution_per_customer = (
        params.average_order_value
        * (1 - params.material_cost_ratio)
    )

    if contribution_per_customer <= 0:
        return {
            "break_even_daily_customers": None,
            "break_even_monthly_revenue": None,
            "fixed_monthly_costs": fixed_costs,
            "message": "Break-even point cannot be calculated."
        }

    # Break-even daily customers
    break_even_daily = (
        fixed_costs /
        (30 * contribution_per_customer)
    )

    # Round up to a whole customer
    break_even_daily_rounded = math.ceil(break_even_daily)

    # Break-even monthly revenue
    break_even_revenue = (
        fixed_costs / (1 - params.material_cost_ratio)
    )

    return {
        "break_even_daily_customers": break_even_daily,
        "break_even_daily_customers_rounded": break_even_daily_rounded,
        "break_even_monthly_revenue": break_even_revenue,
        "fixed_monthly_costs": fixed_costs
    }


# ==========================================
# 9. Budget Assessment
# ==========================================

def assess_budget(initial_investment, budget):

    difference = budget - initial_investment

    if difference >= 0:
        status = "Within Budget"
        remaining_budget = difference
        exceeded_amount = 0

    else:
        status = "Over Budget"
        remaining_budget = 0
        exceeded_amount = abs(difference)

    return {
        "budget": budget,
        "initial_investment": initial_investment,
        "status": status,
        "remaining_budget": remaining_budget,
        "exceeded_amount": exceeded_amount
    }

# ==========================================
# 10. Sensitivity Analysis
# ==========================================

def calculate_sensitivity(params, customer_levels=None):

    if customer_levels is None:
        customer_levels = [80, 100, 120, 150, 180, 200]

    initial = calculate_initial_investment(params)

    initial_investment = (
        initial["total_initial_investment"]
    )

    results = []

    for customers in customer_levels:

        performance = calculate_monthly_performance(
            params,
            daily_customers=customers
        )

        monthly_profit = performance["monthly_profit"]

        payback = calculate_payback_period(
            initial_investment,
            monthly_profit
        )

        results.append({
            "daily_customers": customers,
            "monthly_revenue": performance["monthly_revenue"],
            "monthly_profit": monthly_profit,
            "payback_months": payback
        })

    return results

# ==========================================
# 11. Return on Investment (ROI)
# ==========================================

def calculate_roi(initial_investment, monthly_profit):

    if initial_investment <= 0:
        return None

    monthly_roi = (
        monthly_profit / initial_investment
    )

    annual_roi = monthly_roi * 12

    return {
        "monthly_roi": monthly_roi,
        "annual_roi": annual_roi
    }

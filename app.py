
import streamlit as st
import pandas as pd
import plotly.express as px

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


# ==========================================
# 1. Page Configuration
# ==========================================

st.set_page_config(
    page_title="Restaurant Investment AI",
    page_icon="🍜",
    layout="wide"
)

st.title("🍜 Restaurant Franchise Investment System")
st.caption(
    "AI-powered Restaurant Investment Analysis and Decision Support"
)

st.divider()


# ==========================================
# 2. Sidebar - User Inputs
# ==========================================

st.sidebar.header("Investment Parameters")

st.sidebar.subheader("Basic Information")

brand_name = st.sidebar.text_input(
    "Restaurant Brand",
    value="Example Milk Tea Brand"
)

store_area = st.sidebar.number_input(
    "Store Area (sqm)",
    min_value=1.0,
    value=40.0
)

employees = st.sidebar.number_input(
    "Number of Employees",
    min_value=0,
    value=4,
    step=1
)

budget = st.sidebar.number_input(
    "Investment Budget (¥)",
    min_value=0.0,
    value=300000.0,
    step=10000.0
)


st.sidebar.subheader("Initial Investment")

franchise_fee = st.sidebar.number_input(
    "Franchise Fee (¥)",
    min_value=0.0,
    value=80000.0
)

monthly_rent = st.sidebar.number_input(
    "Monthly Rent (¥)",
    min_value=0.0,
    value=10000.0
)

deposit_months = st.sidebar.number_input(
    "Rent Deposit (Months)",
    min_value=0,
    value=3,
    step=1
)

decoration_cost = st.sidebar.number_input(
    "Decoration Cost per sqm (¥)",
    min_value=0.0,
    value=1500.0
)

equipment_cost = st.sidebar.number_input(
    "Equipment Cost (¥)",
    min_value=0.0,
    value=100000.0
)

initial_material_cost = st.sidebar.number_input(
    "Initial Material Cost (¥)",
    min_value=0.0,
    value=15000.0
)

other_initial_cost = st.sidebar.number_input(
    "Other Initial Costs (¥)",
    min_value=0.0,
    value=20000.0
)


st.sidebar.subheader("Monthly Operations")

average_salary = st.sidebar.number_input(
    "Average Employee Salary (¥)",
    min_value=0.0,
    value=5000.0
)

daily_customers = st.sidebar.number_input(
    "Daily Customers",
    min_value=0,
    value=150,
    step=10
)

average_order_value = st.sidebar.number_input(
    "Average Order Value (¥)",
    min_value=0.0,
    value=18.0
)

material_cost_ratio = st.sidebar.slider(
    "Material Cost Ratio",
    min_value=0.0,
    max_value=1.0,
    value=0.35,
    step=0.01
)

monthly_utilities = st.sidebar.number_input(
    "Monthly Utilities (¥)",
    min_value=0.0,
    value=2500.0
)

monthly_other_cost = st.sidebar.number_input(
    "Other Monthly Costs (¥)",
    min_value=0.0,
    value=3000.0
)


# ==========================================
# 3. Create Investment Parameters
# ==========================================

params = InvestmentParameters(

    brand_name=brand_name,
    store_area=store_area,
    employees=int(employees),

    franchise_fee=franchise_fee,
    monthly_rent=monthly_rent,
    deposit_months=int(deposit_months),
    decoration_cost_per_sqm=decoration_cost,
    equipment_cost=equipment_cost,
    initial_material_cost=initial_material_cost,
    other_initial_cost=other_initial_cost,

    average_salary=average_salary,
    daily_customers=daily_customers,
    average_order_value=average_order_value,
    material_cost_ratio=material_cost_ratio,
    monthly_utilities=monthly_utilities,
    monthly_other_cost=monthly_other_cost
)


# ==========================================
# 4. Calculate Investment Results
# ==========================================

try:

    validate_parameters(params)

    result = calculate_investment(params)

    scenarios = calculate_scenarios(params)

    break_even = calculate_break_even(params)

    initial = result["initial_investment"]

    performance = result["monthly_performance"]

    total_investment = initial["total_initial_investment"]

    monthly_profit = performance["monthly_profit"]

    budget_result = assess_budget(
        total_investment,
        budget
    )

    roi = calculate_roi(
        total_investment,
        monthly_profit
    )


    # ==========================================
    # 5. Investment Overview
    # ==========================================

    st.header("1. Investment Overview")

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Initial Investment",
        f"¥{total_investment:,.0f}"
    )

    col2.metric(
        "Monthly Revenue",
        f"¥{performance['monthly_revenue']:,.0f}"
    )

    col3.metric(
        "Monthly Net Profit",
        f"¥{monthly_profit:,.0f}"
    )

    payback = result["payback_months"]

    col4.metric(
        "Payback Period",
        f"{payback:.2f} Months" if payback is not None else "N/A"
    )


    # ==========================================
    # 6. Budget Assessment
    # ==========================================

    st.header("2. Budget Assessment")

    col1, col2 = st.columns(2)

    col1.metric(
        "Available Budget",
        f"¥{budget:,.0f}"
    )

    if budget_result["status"] == "Within Budget":

        col2.success(
            f"Within Budget: ¥{budget_result['remaining_budget']:,.0f} remaining"
        )

    else:

        col2.error(
            f"Over Budget: ¥{budget_result['exceeded_amount']:,.0f}"
        )


    # ==========================================
    # 7. Initial Investment Breakdown
    # ==========================================

    st.header("3. Initial Investment Breakdown")

    investment_data = pd.DataFrame({
        "Category": [
            "Franchise Fee",
            "Rent Deposit",
            "Decoration",
            "Equipment",
            "Initial Materials",
            "Other Costs"
        ],

        "Amount": [
            initial["franchise_fee"],
            initial["rent_deposit"],
            initial["decoration_cost"],
            initial["equipment_cost"],
            initial["initial_material_cost"],
            initial["other_initial_cost"]
        ]
    })

    col1, col2 = st.columns(2)

    with col1:

        fig_pie = px.pie(
            investment_data,
            names="Category",
            values="Amount",
            title="Investment Cost Distribution",
            hole=0.4
        )

        st.plotly_chart(
            fig_pie,
            use_container_width=True
        )

    with col2:

        st.dataframe(
            investment_data,
            use_container_width=True,
            hide_index=True
        )


    # ==========================================
    # 8. Monthly Operating Analysis
    # ==========================================

    st.header("4. Monthly Operating Analysis")

    operating_data = pd.DataFrame({

        "Category": [
            "Rent",
            "Labor",
            "Materials",
            "Utilities",
            "Other Costs"
        ],

        "Amount": [
            performance["rent_cost"],
            performance["labor_cost"],
            performance["material_cost"],
            performance["utilities_cost"],
            performance["other_operating_cost"]
        ]
    })

    fig_cost = px.bar(
        operating_data,
        x="Category",
        y="Amount",
        title="Monthly Operating Cost Breakdown",
        text_auto=".2s"
    )

    st.plotly_chart(
        fig_cost,
        use_container_width=True
    )


    # ==========================================
    # 9. Break-even Analysis
    # ==========================================

    st.header("5. Break-even Analysis")

    if break_even["break_even_daily_customers"] is not None:

        be_customers = break_even[
            "break_even_daily_customers_rounded"
        ]

        col1, col2 = st.columns(2)

        col1.metric(
            "Minimum Daily Customers",
            f"{be_customers} People"
        )

        col2.metric(
            "Break-even Monthly Revenue",
            f"¥{break_even['break_even_monthly_revenue']:,.0f}"
        )

        if daily_customers >= be_customers:

            st.success(
                "Current daily customer volume is above the break-even point."
            )

        else:

            st.warning(
                "Current daily customer volume is below the break-even point."
            )

    else:

        st.warning("Break-even point cannot be calculated.")


    # ==========================================
    # 10. Scenario Analysis
    # ==========================================

    st.header("6. Business Scenario Analysis")

    scenario_data = pd.DataFrame([
        {
            "Scenario": name,
            "Monthly Revenue": data["monthly_revenue"],
            "Monthly Profit": data["monthly_profit"],
            "Payback Period": data["payback_months"]
        }
        for name, data in scenarios.items()
    ])

    st.dataframe(
        scenario_data,
        use_container_width=True,
        hide_index=True
    )

    fig_scenario = px.bar(
        scenario_data,
        x="Scenario",
        y="Monthly Profit",
        color="Scenario",
        title="Monthly Profit Under Different Scenarios",
        text_auto=".2s"
    )

    st.plotly_chart(
        fig_scenario,
        use_container_width=True
    )


    # ==========================================
    # 11. Sensitivity Analysis
    # ==========================================

    st.header("7. Customer Sensitivity Analysis")

    sensitivity = calculate_sensitivity(params)

    sensitivity_df = pd.DataFrame(sensitivity)

    fig_sensitivity = px.line(
        sensitivity_df,
        x="daily_customers",
        y="monthly_profit",
        markers=True,
        title="Daily Customers vs Monthly Net Profit",
        labels={
            "daily_customers": "Daily Customers",
            "monthly_profit": "Monthly Net Profit (¥)"
        }
    )

    st.plotly_chart(
        fig_sensitivity,
        use_container_width=True
    )

    st.dataframe(
        sensitivity_df,
        use_container_width=True,
        hide_index=True
    )


    # ==========================================
    # 12. ROI Analysis
    # ==========================================

    st.header("8. Return on Investment")

    if roi is not None:

        col1, col2 = st.columns(2)

        col1.metric(
            "Monthly ROI",
            f"{roi['monthly_roi'] * 100:.2f}%"
        )

        col2.metric(
            "Simple Annual ROI",
            f"{roi['annual_roi'] * 100:.2f}%"
        )


    # ==========================================
    # 13. Investment Summary
    # ==========================================

    st.header("9. Investment Summary")

    st.write(f"**Brand:** {brand_name}")

    st.write(f"**Store Area:** {store_area} sqm")

    st.write(f"**Daily Customers:** {daily_customers}")

    st.write(f"**Initial Investment:** ¥{total_investment:,.2f}")

    st.write(f"**Monthly Net Profit:** ¥{monthly_profit:,.2f}")

    if payback is not None:
        st.write(f"**Estimated Payback:** {payback:.2f} months")
    else:
        st.write("**Estimated Payback:** Cannot be achieved under current assumptions.")

    st.caption(
        "All results are estimates based on user-provided assumptions. "
        "They do not guarantee actual business performance."
    )

except (ValueError, TypeError) as error:

    st.error(f"Invalid investment parameters: {error}")

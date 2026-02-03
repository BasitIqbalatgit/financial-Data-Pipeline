"""
Streamlit UI for Financial Data Pipeline

A web interface for managing and visualizing financial data from SEC filings.

Production-grade features:
- Data lineage tracking and display
- Filing version comparison
- Confidence scoring visualization
- Context-aware validation
"""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime
import sys
import os
import json

# Add modules to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from modules.database import FinancialDatabase
from modules.automation import PipelineOrchestrator
from modules.validation import full_validation, validate_with_lineage, ValidationResult
from modules.normalization import normalize_and_calculate
from modules.lineage import DataLineage


# Page configuration
st.set_page_config(
    page_title="Financial Data Pipeline",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize session state (thread-safe database instance)
if 'db' not in st.session_state:
    st.session_state.db = FinancialDatabase("financial_data.db")

if 'orchestrator' not in st.session_state:
    st.session_state.orchestrator = PipelineOrchestrator("financial_data.db")


def main():
    """Main application."""
    st.title("📊 Financial Data Pipeline Dashboard")
    st.markdown("---")
    
    # Sidebar navigation
    st.sidebar.title("Navigation")
    
    st.sidebar.subheader("Core")
    page = st.sidebar.radio(
        "Select Page",
        ["Dashboard", "View Data", "Manage Companies", "Run Pipeline", "Schedule Automation", "Data Validation",
         "Data Lineage", "Filing Versions"],
        label_visibility="collapsed"
    )
    
    if page == "Dashboard":
        show_dashboard()
    elif page == "View Data":
        show_view_data()
    elif page == "Manage Companies":
        show_manage_companies()
    elif page == "Run Pipeline":
        show_run_pipeline()
    elif page == "Schedule Automation":
        show_schedule_automation()
    elif page == "Data Validation":
        show_data_validation()
    elif page == "Data Lineage":
        show_data_lineage()
    elif page == "Filing Versions":
        show_filing_versions()


def show_dashboard():
    """Display main dashboard with overview statistics."""
    st.header("Dashboard Overview")
    
    db = st.session_state.db
    
    try:
        with db._get_connection() as conn:
            # Get statistics
            companies_df = pd.read_sql_query("SELECT COUNT(*) as count FROM companies", conn)
            filings_df = pd.read_sql_query("SELECT COUNT(*) as count FROM filings", conn)
            data_points_df = pd.read_sql_query("SELECT COUNT(*) as count FROM financial_data", conn)
            
            # Display metrics
            col1, col2, col3 = st.columns(3)
            
            with col1:
                st.metric("Companies Tracked", companies_df['count'].iloc[0])
            
            with col2:
                st.metric("Filings Processed", filings_df['count'].iloc[0])
            
            with col3:
                st.metric("Data Points", data_points_df['count'].iloc[0])
            
            st.markdown("---")
            
            # Recent filings
            st.subheader("Recent Filings")
            recent_filings = pd.read_sql_query(
                """SELECT f.filing_type, f.filing_date, c.company_name, c.ticker, f.filing_reference
                   FROM filings f
                   JOIN companies c ON f.company_id = c.company_id
                   ORDER BY f.processed_at DESC
                   LIMIT 10""",
                conn
            )
            
            if not recent_filings.empty:
                st.dataframe(recent_filings, use_container_width=True)
            else:
                st.info("No filings processed yet. Run the pipeline to get started!")
            
            # Top companies by data points
            st.subheader("Companies by Data Points")
            company_stats = pd.read_sql_query(
                """SELECT c.company_name, c.ticker, COUNT(fd.id) as data_points
                   FROM companies c
                   LEFT JOIN financial_data fd ON c.company_id = fd.company_id
                   GROUP BY c.company_id, c.company_name, c.ticker
                   ORDER BY data_points DESC
                   LIMIT 10""",
                conn
            )
            
            if not company_stats.empty:
                fig = px.bar(
                    company_stats,
                    x='company_name',
                    y='data_points',
                    title='Data Points per Company',
                    labels={'company_name': 'Company', 'data_points': 'Data Points'}
                )
                fig.update_xaxes(tickangle=45)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No data available yet.")
            
    except Exception as e:
        st.error(f"Error loading dashboard: {str(e)}")


def show_view_data():
    """Display and query financial data."""
    st.header("View Financial Data")
    
    db = st.session_state.db
    
    try:
        with db._get_connection() as conn:
            # Get list of companies
            companies = pd.read_sql_query(
                "SELECT company_id, company_name, ticker FROM companies ORDER BY company_name",
                conn
            )
            
            if companies.empty:
                st.warning("No companies in database. Add a company first!")
                return
            
            # Company selection
            col1, col2 = st.columns(2)
            
            with col1:
                selected_company = st.selectbox(
                    "Select Company",
                    options=companies['company_id'].tolist(),
                    format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0]
                )
            
            # Metric selection
            available_metrics = pd.read_sql_query(
                """SELECT DISTINCT metric_name 
                   FROM financial_data 
                   WHERE company_id = ? 
                   ORDER BY metric_name""",
                conn,
                params=(selected_company,)
            )
            
            with col2:
                selected_metric = st.selectbox(
                    "Select Metric",
                    options=['All'] + available_metrics['metric_name'].tolist()
                )
            
            # Date range filter
            col3, col4 = st.columns(2)
            with col3:
                start_date = st.date_input("Start Date", value=None)
            with col4:
                end_date = st.date_input("End Date", value=None)
            
            # Query data
            query = """SELECT metric_name, value, period_date, period_type, filing_date, filing_reference
                       FROM financial_data
                       WHERE company_id = ?"""
            params = [selected_company]
            
            if selected_metric != 'All':
                query += " AND metric_name = ?"
                params.append(selected_metric)
            
            if start_date:
                query += " AND period_date >= ?"
                params.append(start_date.strftime('%Y-%m-%d'))
            
            if end_date:
                query += " AND period_date <= ?"
                params.append(end_date.strftime('%Y-%m-%d'))
            
            query += " ORDER BY period_date DESC"
            
            data = pd.read_sql_query(query, conn, params=params)
            
            if data.empty:
                st.info("No data found for the selected criteria.")
                return
            
            # Display data table
            st.subheader("Data Table")
            st.dataframe(data, use_container_width=True)
            
            # Visualizations
            if selected_metric != 'All' and len(data) > 0:
                st.subheader(f"{selected_metric} Over Time")
                
                # Prepare data for visualization
                viz_data = data[data['metric_name'] == selected_metric].copy()
                viz_data['period_date'] = pd.to_datetime(viz_data['period_date'], errors='coerce')
                viz_data = viz_data.sort_values('period_date')
                
                if not viz_data.empty:
                    fig = px.line(
                        viz_data,
                        x='period_date',
                        y='value',
                        title=f'{selected_metric} Over Time',
                        markers=True
                    )
                    fig.update_layout(
                        xaxis_title="Period Date",
                        yaxis_title="Value",
                        hovermode='x unified'
                    )
                    st.plotly_chart(fig, use_container_width=True)
            
            # Multi-metric comparison
            if selected_metric == 'All' and len(data) > 0:
                st.subheader("Metrics Comparison")
                
                # Group by metric and period
                pivot_data = data.pivot_table(
                    index='period_date',
                    columns='metric_name',
                    values='value',
                    aggfunc='first'
                )
                
                if not pivot_data.empty:
                    fig = go.Figure()
                    
                    for metric in pivot_data.columns:
                        fig.add_trace(go.Scatter(
                            x=pivot_data.index,
                            y=pivot_data[metric],
                            mode='lines+markers',
                            name=metric
                        ))
                    
                    fig.update_layout(
                        title="All Metrics Over Time",
                        xaxis_title="Period Date",
                        yaxis_title="Value",
                        hovermode='x unified',
                        height=500
                    )
                    st.plotly_chart(fig, use_container_width=True)
                    
    except Exception as e:
        st.error(f"Error loading data: {str(e)}")


def show_manage_companies():
    """Manage companies: Add, Update, Delete."""
    st.header("Manage Companies")
    
    db = st.session_state.db
    
    # Create tabs for different operations
    tab1, tab2, tab3 = st.tabs(["➕ Add Company", "✏️ Update Company", "🗑️ Delete Company"])
    
    with tab1:
        st.subheader("Add a New Company")
        st.markdown("Add a new company to track in the pipeline.")
        
        with st.form("add_company_form"):
            col1, col2 = st.columns(2)
            
            with col1:
                company_name = st.text_input("Company Name *", placeholder="Apple Inc.")
                cik_number = st.text_input("CIK Number *", placeholder="0000320193")
            
            with col2:
                ticker = st.text_input("Ticker Symbol *", placeholder="AAPL")
                sector = st.text_input("Sector", placeholder="Technology")
            
            industry = st.text_input("Industry", placeholder="Consumer Electronics")
            
            submitted = st.form_submit_button("Add Company", type="primary")
            
            if submitted:
                if not all([company_name, cik_number, ticker]):
                    st.error("Please fill in all required fields (marked with *)")
                else:
                    try:
                        db.insert_company(
                            company_id=ticker,
                            company_name=company_name,
                            cik_number=cik_number,
                            ticker=ticker,
                            sector=sector if sector else None,
                            industry=industry if industry else None
                        )
                        st.success(f"✅ Successfully added {company_name} ({ticker})!")
                        st.info("The company has been added. Run the pipeline to fetch financial data.")
                    except Exception as e:
                        st.error(f"Error adding company: {str(e)}")
    
    with tab2:
        st.subheader("Update Company Information")
        
        try:
            with db._get_connection() as conn:
                companies = pd.read_sql_query(
                    "SELECT company_id, company_name, ticker FROM companies ORDER BY company_name",
                    conn
                )
            
            if companies.empty:
                st.warning("No companies in database. Add a company first!")
            else:
                selected_company_id = st.selectbox(
                    "Select Company to Update",
                    options=companies['company_id'].tolist(),
                    format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0]
                )
                
                # Get current company data
                try:
                    company_data = db.get_company(selected_company_id)
                except AttributeError:
                    st.error("⚠️ Please restart the Streamlit app to load the latest database methods.")
                    st.stop()
                    return
                
                if company_data:
                    st.info(f"Current information for {company_data['company_name']}")
                    
                    with st.form("update_company_form"):
                        col1, col2 = st.columns(2)
                        
                        with col1:
                            new_company_name = st.text_input(
                                "Company Name",
                                value=company_data.get('company_name', ''),
                                placeholder="Apple Inc."
                            )
                            new_cik_number = st.text_input(
                                "CIK Number",
                                value=company_data.get('cik_number', ''),
                                placeholder="0000320193"
                            )
                        
                        with col2:
                            new_ticker = st.text_input(
                                "Ticker Symbol",
                                value=company_data.get('ticker', ''),
                                placeholder="AAPL"
                            )
                            new_sector = st.text_input(
                                "Sector",
                                value=company_data.get('sector', '') or '',
                                placeholder="Technology"
                            )
                        
                        new_industry = st.text_input(
                            "Industry",
                            value=company_data.get('industry', '') or '',
                            placeholder="Consumer Electronics"
                        )
                        
                        submitted = st.form_submit_button("Update Company", type="primary")
                        
                        if submitted:
                            try:
                                # Only update fields that have changed
                                update_data = {}
                                if new_company_name != company_data.get('company_name'):
                                    update_data['company_name'] = new_company_name
                                if new_cik_number != company_data.get('cik_number'):
                                    update_data['cik_number'] = new_cik_number
                                if new_ticker != company_data.get('ticker'):
                                    update_data['ticker'] = new_ticker
                                if new_sector != (company_data.get('sector') or ''):
                                    update_data['sector'] = new_sector if new_sector else None
                                if new_industry != (company_data.get('industry') or ''):
                                    update_data['industry'] = new_industry if new_industry else None
                                
                                if update_data:
                                    success = db.update_company(selected_company_id, **update_data)
                                    if success:
                                        st.success(f"✅ Successfully updated {company_data['company_name']}!")
                                        st.rerun()  # Refresh to show updated data
                                    else:
                                        st.error("Failed to update company. Company may not exist.")
                                else:
                                    st.info("No changes detected.")
                            except Exception as e:
                                st.error(f"Error updating company: {str(e)}")
                else:
                    st.error("Company not found.")
        except Exception as e:
            st.error(f"Error loading companies: {str(e)}")
    
    with tab3:
        st.subheader("Delete Company")
        st.warning("⚠️ This action cannot be undone!")
        
        try:
            with db._get_connection() as conn:
                companies = pd.read_sql_query(
                    "SELECT company_id, company_name, ticker FROM companies ORDER BY company_name",
                    conn
                )
            
            if companies.empty:
                st.warning("No companies in database.")
            else:
                selected_company_id = st.selectbox(
                    "Select Company to Delete",
                    options=companies['company_id'].tolist(),
                    format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0],
                    key="delete_company_select"
                )
                
                # Get company info
                try:
                    company_data = db.get_company(selected_company_id)
                except AttributeError:
                    st.error("⚠️ Please restart the Streamlit app to load the latest database methods.")
                    st.stop()
                    return
                
                if company_data:
                    st.info(f"Company: {company_data['company_name']} ({company_data.get('ticker', 'N/A')})")
                    
                    # Show data statistics
                    with db._get_connection() as conn:
                        data_count = pd.read_sql_query(
                            "SELECT COUNT(*) as count FROM financial_data WHERE company_id = ?",
                            conn,
                            params=(selected_company_id,)
                        ).iloc[0]['count']
                        
                        filings_count = pd.read_sql_query(
                            "SELECT COUNT(*) as count FROM filings WHERE company_id = ?",
                            conn,
                            params=(selected_company_id,)
                        ).iloc[0]['count']
                    
                    col1, col2 = st.columns(2)
                    with col1:
                        st.metric("Data Points", data_count)
                    with col2:
                        st.metric("Filings", filings_count)
                    
                    cascade = st.checkbox(
                        "Also delete all financial data and filings",
                        value=False,
                        help="If unchecked, only the company record will be deleted. Financial data and filings will remain orphaned."
                    )
                    
                    if st.button("🗑️ Delete Company", type="primary"):
                        try:
                            success = db.delete_company(selected_company_id, cascade=cascade)
                            if success:
                                st.success(f"✅ Successfully deleted {company_data['company_name']}!")
                                if cascade:
                                    st.info(f"Deleted {data_count} data points and {filings_count} filings.")
                                st.rerun()  # Refresh to show updated list
                            else:
                                st.error("Failed to delete company. Company may not exist.")
                        except Exception as e:
                            st.error(f"Error deleting company: {str(e)}")
                else:
                    st.error("Company not found.")
        except Exception as e:
            st.error(f"Error loading companies: {str(e)}")


def show_run_pipeline():
    """Run the financial data pipeline."""
    st.header("Run Pipeline")
    
    db = st.session_state.db
    
    try:
        with db._get_connection() as conn:
            # Get list of companies
            companies = pd.read_sql_query(
                "SELECT company_id, company_name, ticker, cik_number FROM companies",
                conn
            )
        
            if companies.empty:
                st.warning("No companies in database. Add a company first!")
                return
            
            st.subheader("Pipeline Configuration")
            
            col1, col2 = st.columns(2)
            
            with col1:
                filing_type = st.selectbox(
                    "Filing Type",
                    options=["10-K", "10-Q"],
                    help="10-K: Annual report, 10-Q: Quarterly report"
                )
            
            with col2:
                selected_companies = st.multiselect(
                    "Select Companies to Process",
                    options=companies['company_id'].tolist(),
                    default=companies['company_id'].tolist(),
                    format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0]
                )
            
            if st.button("🚀 Run Pipeline", type="primary"):
                if not selected_companies:
                    st.error("Please select at least one company.")
                    return
                
                progress_bar = st.progress(0)
                status_text = st.empty()
                results_container = st.container()
                
                orchestrator = st.session_state.orchestrator
                
                # Clear existing companies and add selected ones (thread-safe)
                with orchestrator._lock:
                    orchestrator.companies = []
                for company_id in selected_companies:
                    company_info = companies[companies['company_id'] == company_id].iloc[0]
                    orchestrator.add_company(
                        company_info['cik_number'],
                        company_info['ticker'],
                        company_info['company_name']
                    )
                
                # Run pipeline
                total = len(selected_companies)
                success_count = 0
                failure_count = 0
                
                with results_container:
                    st.subheader("Processing Results")
                    results_placeholder = st.empty()
                    results = []
                    
                    for idx, company_id in enumerate(selected_companies):
                        company_info = companies[companies['company_id'] == company_id].iloc[0]
                        
                        status_text.text(f"Processing {company_info['company_name']}... ({idx + 1}/{total})")
                        progress_bar.progress((idx + 1) / total)
                        
                        success = orchestrator.process_company(
                            company_info['cik_number'],
                            company_info['ticker'],
                            company_info['company_name'],
                            filing_type
                        )
                        
                        if success:
                            success_count += 1
                            results.append({
                                "Company": company_info['company_name'],
                                "Status": "✅ Success",
                                "Message": "Data processed successfully"
                            })
                        else:
                            failure_count += 1
                            results.append({
                                "Company": company_info['company_name'],
                                "Status": "❌ Failed",
                                "Message": "Failed to process data"
                            })
                    
                    results_df = pd.DataFrame(results)
                    results_placeholder.dataframe(results_df, use_container_width=True)
                
                status_text.empty()
                progress_bar.empty()
                
                st.success(f"Pipeline completed! {success_count} succeeded, {failure_count} failed.")
            
    except Exception as e:
        st.error(f"Error running pipeline: {str(e)}")


def show_schedule_automation():
    """Configure automated pipeline scheduling."""
    st.header("Schedule Automation")
    st.markdown("Configure automatic pipeline runs at specified times.")
    
    orchestrator = st.session_state.orchestrator
    
    # Check if scheduler is running
    st.subheader("Scheduler Status")
    
    st.info("""
    **Note**: The scheduler needs to run in a separate process/terminal because it runs indefinitely.
    Use one of the methods below to schedule automated runs.
    """)
    
    tab1, tab2, tab3 = st.tabs(["📅 Daily Schedule", "📆 Weekly Schedule", "💻 Command Line"])
    
    with tab1:
        st.subheader("Daily Automated Runs")
        st.markdown("Schedule the pipeline to run automatically every day at a specific time.")
        
        col1, col2 = st.columns(2)
        
        with col1:
            daily_time = st.time_input(
                "Run Time",
                value=datetime.strptime("03:00", "%H:%M").time(),
                help="Time of day to run the pipeline (24-hour format)"
            )
        
        with col2:
            daily_filing_type = st.selectbox(
                "Filing Type",
                options=["10-K", "10-Q"],
                index=0,
                help="Type of filing to process"
            )
        
        st.code(f"""
# To schedule daily runs, run this command in a separate terminal:
python main.py --mode schedule --time {daily_time.strftime('%H:%M')} --filing-type {daily_filing_type}

# Or use Python code:
from modules.automation import PipelineOrchestrator

orchestrator = PipelineOrchestrator('financial_data.db')
# Add your companies first
orchestrator.add_company('0000320193', 'AAPL', 'Apple Inc.')
# Schedule daily run
orchestrator.schedule_daily_run(time_str='{daily_time.strftime('%H:%M')}', filing_type='{daily_filing_type}')
# Start scheduler (runs indefinitely)
orchestrator.start_scheduler()
        """, language='python')
        
        st.warning("⚠️ The scheduler must run continuously in a background process/terminal. It will check every minute for scheduled tasks.")
    
    with tab2:
        st.subheader("Weekly Automated Runs")
        st.markdown("Schedule the pipeline to run automatically on a specific day of the week.")
        
        col1, col2, col3 = st.columns(3)
        
        with col1:
            weekly_day = st.selectbox(
                "Day of Week",
                options=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
                index=0
            )
        
        with col2:
            weekly_time = st.time_input(
                "Run Time",
                value=datetime.strptime("03:00", "%H:%M").time(),
                help="Time of day to run the pipeline",
                key="weekly_time"
            )
        
        with col3:
            weekly_filing_type = st.selectbox(
                "Filing Type",
                options=["10-K", "10-Q"],
                index=0,
                key="weekly_filing_type"
            )
        
        st.code(f"""
# To schedule weekly runs, use Python code:
from modules.automation import PipelineOrchestrator

orchestrator = PipelineOrchestrator('financial_data.db')
# Add your companies first
orchestrator.add_company('0000320193', 'AAPL', 'Apple Inc.')
# Schedule weekly run
orchestrator.schedule_weekly_run(
    day='{weekly_day.lower()}',
    time_str='{weekly_time.strftime('%H:%M')}',
    filing_type='{weekly_filing_type}'
)
# Start scheduler (runs indefinitely)
orchestrator.start_scheduler()
        """, language='python')
    
    with tab3:
        st.subheader("Command Line Usage")
        st.markdown("Schedule automation using the command-line script.")
        
        st.code("""
# Run pipeline once (immediate execution)
python main.py --mode run --filing-type 10-K

# Schedule daily runs at 3:00 AM
python main.py --mode schedule --time 03:00 --filing-type 10-K

# Schedule daily runs at 2:30 PM
python main.py --mode schedule --time 14:30 --filing-type 10-Q

# Available arguments:
#   --mode {run, schedule}    : Run once or schedule (default: run)
#   --time TIME                : Time for scheduled jobs (HH:MM format, default: 03:00)
#   --filing-type {10-K, 10-Q} : Type of filing to process (default: 10-K)
#   --db-path PATH             : Path to database file (default: financial_data.db)
        """, language='bash')
        
        st.info("""
        **How it works:**
        1. The script reads companies from `main.py` (you need to edit the `example_companies` list)
        2. For scheduling mode, it sets up the schedule and starts the scheduler loop
        3. The scheduler runs indefinitely, checking every minute for scheduled tasks
        4. Press `Ctrl+C` to stop the scheduler
        """)
        
        st.warning("""
        **Important Notes:**
        - The scheduler must run continuously - keep the terminal/process running
        - For production, consider using a task scheduler (Windows Task Scheduler, cron, systemd)
        - The scheduler processes all companies in the orchestrator's company list
        - Make sure companies are added before scheduling runs
        """)


def show_data_validation():
    """Show data validation results."""
    st.header("Data Validation")
    
    db = st.session_state.db
    
    try:
        # Get list of companies
        with db._get_connection() as conn:
            companies = pd.read_sql_query(
                "SELECT company_id, company_name, ticker FROM companies ORDER BY company_name",
                conn
            )
        
        if companies.empty:
            st.warning("No companies in database.")
            return
        
        selected_company = st.selectbox(
            "Select Company",
            options=companies['company_id'].tolist(),
            format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0]
        )
        
        # Get latest data for the company (thread-safe)
        latest_data = db.get_financial_data(selected_company)
        
        if not latest_data:
            st.info("No data available for validation.")
            return
        
        # Get the most recent period
        latest_period = max([d['period_date'] for d in latest_data])
        period_data = {d['metric_name']: d['value'] for d in latest_data if d['period_date'] == latest_period}
        
        st.subheader(f"Validation Results for Latest Period: {latest_period}")
        
        # Run validation
        validation_result = full_validation(period_data)
        
        col1, col2 = st.columns(2)
        
        with col1:
            if validation_result['valid']:
                st.success("✅ Data is Valid")
            else:
                st.error("❌ Data Validation Failed")
        
        with col2:
            st.metric("Issues Found", len(validation_result['issues']))
        
        # Display issues
        if validation_result['issues']:
            st.subheader("Validation Issues")
            for issue in validation_result['issues']:
                st.warning(f"⚠️ {issue}")
            
            # Check if issues suggest unit mismatch or old data
            unit_mismatch_detected = any('unit mismatch' in issue.lower() or 'old data' in issue.lower() 
                                        for issue in validation_result['issues'])
            
            if unit_mismatch_detected:
                st.info("💡 **Solution**: The validation errors are likely due to old data with inconsistent units. "
                       "Please go to the 'Run Pipeline' page and re-run the pipeline for this company to fetch fresh data "
                       "with corrected unit conversion.")
        else:
            st.success("No validation issues found!")
        
        # Display data being validated
        st.subheader("Data Under Validation")
        validation_df = pd.DataFrame([
            {"Metric": k, "Value": f"{v:,.0f}" if isinstance(v, (int, float)) else str(v)}
            for k, v in period_data.items()
        ])
        st.dataframe(validation_df, use_container_width=True)
        
        # Show data source info
        with db._get_connection() as conn:
            filing_info = pd.read_sql_query(
                """SELECT filing_reference, filing_date, processed_at 
                   FROM filings 
                   WHERE company_id = ? 
                   ORDER BY processed_at DESC 
                   LIMIT 1""",
                conn,
                params=(selected_company,)
            )
            if not filing_info.empty:
                st.caption(f"Data source: {filing_info.iloc[0]['filing_reference']} "
                          f"(processed: {filing_info.iloc[0]['processed_at']})")
        
    except Exception as e:
        st.error(f"Error during validation: {str(e)}")


def show_data_lineage():
    """Display data lineage information."""
    st.header("Data Lineage")
    st.markdown("Track the provenance and transformation history of financial data.")
    
    db = st.session_state.db
    
    try:
        with db._get_connection() as conn:
            companies = pd.read_sql_query(
                "SELECT company_id, company_name, ticker FROM companies ORDER BY company_name",
                conn
            )
        
        if companies.empty:
            st.warning("No companies in database.")
            return
        
        col1, col2 = st.columns(2)
        
        with col1:
            selected_company = st.selectbox(
                "Select Company",
                options=companies['company_id'].tolist(),
                format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0],
                key="lineage_company"
            )
        
        # Get available periods
        with db._get_connection() as conn:
            periods = pd.read_sql_query(
                "SELECT DISTINCT period_date FROM financial_data WHERE company_id = ? ORDER BY period_date DESC",
                conn,
                params=(selected_company,)
            )
        
        with col2:
            selected_period = st.selectbox(
                "Select Period",
                options=periods['period_date'].tolist() if not periods.empty else [],
                key="lineage_period"
            )
        
        if not selected_period:
            st.info("No data available for this company.")
            return
        
        # Get data with lineage
        data_with_lineage = db.get_financial_data_with_lineage(selected_company, selected_period)
        
        if not data_with_lineage:
            st.info("No lineage data available.")
            return
        
        st.subheader(f"Lineage for Period: {selected_period}")
        
        # Create lineage table
        lineage_rows = []
        for record in data_with_lineage:
            lineage_rows.append({
                "Metric": record.get('metric_name', 'N/A'),
                "Value": f"{record.get('value', 0):,.0f}" if record.get('value') else "N/A",
                "Extraction Method": record.get('extraction_method', 'N/A'),
                "Taxonomy Version": record.get('taxonomy_version', 'N/A'),
                "Original Tag": record.get('original_tag', 'N/A'),
                "Confidence": f"{record.get('confidence_score', 1.0):.0%}" if record.get('confidence_score') else "N/A"
            })
        
        lineage_df = pd.DataFrame(lineage_rows)
        st.dataframe(lineage_df, use_container_width=True)
        
        # Confidence score visualization
        st.subheader("Confidence Score Distribution")
        
        confidence_data = [
            {
                "Metric": row.get('metric_name'),
                "Confidence": row.get('confidence_score', 1.0) or 1.0
            }
            for row in data_with_lineage if row.get('confidence_score') is not None
        ]
        
        if confidence_data:
            confidence_df = pd.DataFrame(confidence_data)
            
            fig = px.bar(
                confidence_df,
                x='Metric',
                y='Confidence',
                color='Confidence',
                color_continuous_scale=['red', 'yellow', 'green'],
                title='Confidence Scores by Metric'
            )
            fig.update_layout(yaxis_range=[0, 1])
            fig.update_xaxes(tickangle=45)
            st.plotly_chart(fig, use_container_width=True)
        
        # Normalization steps
        st.subheader("Normalization History")
        
        for record in data_with_lineage:
            if record.get('normalization_applied'):
                norm_steps = record.get('normalization_applied')
                if isinstance(norm_steps, str):
                    try:
                        norm_steps = json.loads(norm_steps)
                    except:
                        norm_steps = [norm_steps]
                
                if norm_steps:
                    with st.expander(f"{record.get('metric_name', 'Unknown')} - Normalization Steps"):
                        for step in norm_steps:
                            st.code(step)
        
    except Exception as e:
        st.error(f"Error loading lineage data: {str(e)}")


def show_filing_versions():
    """Display and compare filing versions."""
    st.header("Filing Versions")
    st.markdown("Track restatements and amendments across filing versions.")
    
    db = st.session_state.db
    
    try:
        with db._get_connection() as conn:
            companies = pd.read_sql_query(
                "SELECT company_id, company_name, ticker FROM companies ORDER BY company_name",
                conn
            )
        
        if companies.empty:
            st.warning("No companies in database.")
            return
        
        selected_company = st.selectbox(
            "Select Company",
            options=companies['company_id'].tolist(),
            format_func=lambda x: companies[companies['company_id'] == x]['company_name'].iloc[0],
            key="versions_company"
        )
        
        # Get filing versions
        versions = db.get_filing_versions(selected_company)
        
        if not versions:
            st.info("No filing versions recorded yet. Run the pipeline to populate version data.")
            return
        
        st.subheader("Filing Version History")
        
        # Display versions table
        versions_df = pd.DataFrame([
            {
                "Period End": v.get('period_end_date', 'N/A'),
                "Filing Type": v.get('filing_type', 'N/A'),
                "Version": v.get('version_number', 1),
                "Accession Number": v.get('accession_number', 'N/A'),
                "Filing Date": v.get('filing_date', 'N/A'),
                "Is Current": "Yes" if v.get('is_current') else "No",
                "Reason": v.get('reason', 'original')
            }
            for v in versions
        ])
        
        st.dataframe(versions_df, use_container_width=True)
        
        # Version comparison
        st.subheader("Version Comparison")
        
        periods_with_versions = {}
        for v in versions:
            period = v.get('period_end_date', 'Unknown')
            if period not in periods_with_versions:
                periods_with_versions[period] = []
            periods_with_versions[period].append(v)
        
        # Find periods with multiple versions
        multi_version_periods = {k: v for k, v in periods_with_versions.items() if len(v) > 1}
        
        if multi_version_periods:
            selected_period = st.selectbox(
                "Select Period to Compare Versions",
                options=list(multi_version_periods.keys()),
                key="compare_period"
            )
            
            if selected_period:
                period_versions = multi_version_periods[selected_period]
                st.info(f"Period {selected_period} has {len(period_versions)} versions")
                
                # Show version timeline
                fig = go.Figure()
                
                for v in period_versions:
                    fig.add_trace(go.Scatter(
                        x=[v.get('filing_date')],
                        y=[v.get('version_number')],
                        mode='markers+text',
                        name=f"Version {v.get('version_number')}",
                        text=[f"V{v.get('version_number')}: {v.get('reason')}"],
                        textposition="top center",
                        marker=dict(size=15)
                    ))
                
                fig.update_layout(
                    title=f"Version Timeline for {selected_period}",
                    xaxis_title="Filing Date",
                    yaxis_title="Version Number",
                    showlegend=True
                )
                st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No periods with multiple versions found.")
        
        # Show filings with enhanced metadata
        st.subheader("All Filings")
        
        filings = db.get_all_filings(selected_company)
        
        if filings:
            filings_df = pd.DataFrame([
                {
                    "Filing Type": f.get('filing_type', 'N/A'),
                    "Filing Date": f.get('filing_date', 'N/A'),
                    "Accession Number": f.get('accession_number', 'N/A'),
                    "Period End": f.get('period_end_date', 'N/A'),
                    "Taxonomy Version": f.get('taxonomy_version', 'N/A'),
                    "Is Amended": "Yes" if f.get('is_amended') else "No"
                }
                for f in filings
            ])
            
            st.dataframe(filings_df, use_container_width=True)
        
    except Exception as e:
        st.error(f"Error loading filing versions: {str(e)}")


if __name__ == "__main__":
    main()

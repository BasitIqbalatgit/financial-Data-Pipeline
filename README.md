# Financial Data Pipeline

A comprehensive Python pipeline for extracting, normalizing, validating, and storing financial data from SEC XBRL filings (10-K, 10-Q, etc.).

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Project Structure](#project-structure)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Modules](#modules)
- [Usage Examples](#usage-examples)
- [Streamlit UI](#streamlit-ui)
- [Configuration](#configuration)
- [Database Schema](#database-schema)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)

## 🎯 Overview

This pipeline automates the process of:
1. **Ingesting** financial data from SEC EDGAR XBRL filings
2. **Normalizing** company-specific financial terms to standardized metrics
3. **Validating** data quality and consistency
4. **Storing** time-series financial data in a SQLite database
5. **Automating** scheduled pipeline runs

## ✨ Features

- **XBRL Parsing**: Extract financial data from SEC XBRL filings
- **Data Normalization**: Map company-specific terms to standardized GAAP metrics
- **Data Validation**: Quality checks including balance sheet validation
- **Time-Series Storage**: SQLite database optimized for financial time-series data
- **Automation**: Schedule daily/weekly pipeline runs
- **Web UI**: Streamlit dashboard for data visualization and pipeline management
- **Extensible**: Modular design for easy customization

## 📁 Project Structure

```
financial data pipeline/
├── modules/
│   ├── __init__.py          # Package initialization
│   ├── ingestion.py         # XBRL parsing and SEC API integration
│   ├── normalization.py     # Standardize financial metrics
│   ├── validation.py        # Data quality checks
│   ├── database.py          # SQLite time-series storage
│   └── automation.py        # Pipeline orchestration
├── main.py                  # Main CLI entry point
├── streamlit_app.py         # Streamlit web UI
├── example_usage.py         # Usage examples
├── requirements.txt         # Python dependencies
└── README.md               # This file
```

## 🚀 Installation

### Prerequisites

- Python 3.8 or higher
- pip package manager

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Dependencies

- `requests` - HTTP requests for SEC API
- `beautifulsoup4` - HTML parsing
- `lxml` - XML/XBRL parsing
- `schedule` - Task scheduling
- `streamlit` - Web UI framework
- `plotly` - Interactive charts
- `pandas` - Data manipulation

## 🏃 Quick Start

### 1. Run the Pipeline Once

```bash
python main.py --mode run --filing-type 10-K
```

### 2. Schedule Automated Runs

```bash
python main.py --mode schedule --time 03:00
```

### 3. Launch Streamlit UI

```bash
streamlit run streamlit_app.py
```

### 4. Try Examples

```bash
python example_usage.py
```

## 📦 Modules

### 1. Ingestion Module (`modules/ingestion.py`)

Fetches and parses XBRL filings from SEC EDGAR.

**Key Functions:**
- `fetch_xbrl_data(cik_number, filing_type)` - Fetch XBRL filing from SEC
- `parse_xbrl_file(xbrl_file_path)` - Parse XBRL XML/ZIP files
- `extract_data_from_xbrl(root)` - Extract financial metrics from XBRL

**Example:**
```python
from modules.ingestion import fetch_and_parse_filing

data = fetch_and_parse_filing("0000320193", filing_type="10-K")
print(data)
```

### 2. Normalization Module (`modules/normalization.py`)

Maps company-specific financial terms to standardized metrics.

**Key Functions:**
- `normalize_data(company_data)` - Normalize metric names
- `calculate_derived_metrics(normalized_data)` - Calculate derived metrics
- `normalize_and_calculate(company_data)` - Complete normalization workflow

**Example:**
```python
from modules.normalization import normalize_and_calculate

company_data = {
    "Net Sales": 1000000,
    "Income (Loss) From Continuing Operations": 250000,
}

normalized = normalize_and_calculate(company_data)
# Result: {"Revenue": 1000000, "NetIncome": 250000}
```

### 3. Validation Module (`modules/validation.py`)

Validates financial data for quality and consistency.

**Key Functions:**
- `validate_data(normalized_data)` - Basic validation checks
- `validate_consistency(normalized_data)` - Consistency checks
- `full_validation(normalized_data)` - Complete validation

**Example:**
```python
from modules.validation import full_validation

data = {"Revenue": 1000000, "NetIncome": 250000}
result = full_validation(data)

if result["valid"]:
    print("Data is valid!")
else:
    print(f"Issues: {result['issues']}")
```

### 4. Database Module (`modules/database.py`)

Manages SQLite database for time-series financial data.

**Key Functions:**
- `insert_company(...)` - Add company metadata
- `insert_financial_data(...)` - Insert single data point
- `insert_batch_financial_data(...)` - Insert multiple metrics
- `get_financial_data(...)` - Query financial data

**Example:**
```python
from modules.database import FinancialDatabase

db = FinancialDatabase("financial_data.db")
db.insert_company("AAPL", "Apple Inc.", "0000320193", "AAPL")

db.insert_batch_financial_data(
    company_id="AAPL",
    financial_data={"Revenue": 394328000000, "NetIncome": 99803000000},
    period_date="2023-Q4",
    period_type="annual"
)
```

### 5. Automation Module (`modules/automation.py`)

Orchestrates the complete pipeline workflow.

**Key Functions:**
- `PipelineOrchestrator` - Main orchestrator class
- `process_company(...)` - Process single company
- `run_pipeline(...)` - Run pipeline for all companies
- `schedule_daily_run(...)` - Schedule automated runs

**Example:**
```python
from modules.automation import PipelineOrchestrator

orchestrator = PipelineOrchestrator()
orchestrator.add_company("0000320193", "AAPL", "Apple Inc.")
orchestrator.run_pipeline("10-K")
```

## 💡 Usage Examples

### Example 1: Process a Single Company

```python
from modules.automation import PipelineOrchestrator

orchestrator = PipelineOrchestrator()
orchestrator.add_company("0000320193", "AAPL", "Apple Inc.")
orchestrator.process_company("0000320193", "AAPL", "Apple Inc.", "10-K")
```

### Example 2: Query Financial Data

```python
from modules.database import FinancialDatabase

db = FinancialDatabase()
data = db.get_financial_data("AAPL", metric_name="Revenue")
for record in data:
    print(f"{record['period_date']}: {record['value']}")
```

### Example 3: Manual Pipeline Run

```python
from modules.automation import run_manual_pipeline

companies = [
    ("0000320193", "AAPL", "Apple Inc."),
    ("0000789019", "MSFT", "Microsoft Corporation"),
]

run_manual_pipeline(companies, filing_type="10-K")
```

## 🖥️ Streamlit UI

The Streamlit dashboard provides a web interface for managing the pipeline.

### Launch the UI

```bash
streamlit run streamlit_app.py
```

### Features

1. **Dashboard**: Overview statistics and recent filings
2. **View Data**: Query and visualize financial data with interactive charts
3. **Add Company**: Add new companies to track
4. **Run Pipeline**: Execute pipeline runs with progress tracking
5. **Data Validation**: View validation results for companies

### UI Pages

- **Dashboard**: Overview of companies, filings, and data points
- **View Data**: Interactive data exploration with charts
- **Add Company**: Form to add new companies
- **Run Pipeline**: Execute and monitor pipeline runs
- **Data Validation**: Check data quality

## ⚙️ Configuration

### Command Line Arguments

```bash
python main.py [OPTIONS]

Options:
  --mode {run,schedule}     Pipeline mode (default: run)
  --time TIME                Time for scheduled jobs (HH:MM format)
  --filing-type {10-K,10-Q} Type of filing to process (default: 10-K)
  --db-path PATH             Path to database file (default: financial_data.db)
```

### Database Path

Change the database path in code:

```python
db = FinancialDatabase("custom_path.db")
```

### Company List

Edit the company list in `main.py`:

```python
example_companies = [
    ("0000320193", "AAPL", "Apple Inc."),
    ("0000789019", "MSFT", "Microsoft Corporation"),
]
```

## 🗄️ Database Schema

### Tables

1. **companies**: Company metadata
   - `company_id` (PRIMARY KEY)
   - `company_name`, `cik_number`, `ticker`
   - `sector`, `industry`

2. **filings**: Filing metadata
   - `filing_id` (PRIMARY KEY)
   - `company_id`, `filing_type`, `filing_date`
   - `filing_reference`, `filing_url`

3. **financial_data**: Time-series financial data
   - `id` (PRIMARY KEY)
   - `company_id`, `metric_name`, `value`
   - `period_date`, `period_type`
   - `filing_reference`, `filing_date`

## 🔧 Troubleshooting

### Common Issues

1. **SEC API Rate Limiting**
   - Add delays between requests
   - Use proper User-Agent headers
   - Consider caching responses

2. **XBRL Parsing Errors**
   - Verify XBRL file format
   - Check namespace declarations
   - Ensure file is not corrupted

3. **Database Locked**
   - Ensure database connections are properly closed
   - Check for concurrent access

4. **Missing Dependencies**
   ```bash
   pip install -r requirements.txt
   ```

### Debug Mode

Enable detailed logging:

```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

## 📝 Standardized Metrics

The pipeline normalizes to these standard metrics:

- `Revenue` - Total revenue/sales
- `NetIncome` - Net income/loss
- `TotalAssets` - Total assets
- `TotalLiabilities` - Total liabilities
- `TotalEquity` - Total equity
- `OperatingIncome` - Operating income
- `EarningsPerShare` - Earnings per share
- `GrossProfit` - Gross profit
- `OperatingExpenses` - Operating expenses
- `CashAndCashEquivalents` - Cash and equivalents
- `AccountsReceivable` - Accounts receivable
- `Inventory` - Inventory
- `LongTermDebt` - Long-term debt
- `ShortTermDebt` - Short-term debt

## 🔄 Pipeline Workflow

```
1. Ingestion
   ↓ Fetch XBRL filing from SEC
   ↓ Parse XBRL XML
   ↓ Extract financial metrics
   
2. Normalization
   ↓ Map company-specific terms
   ↓ Calculate derived metrics
   
3. Validation
   ↓ Check data quality
   ↓ Validate consistency
   ↓ Flag issues
   
4. Database
   ↓ Store company metadata
   ↓ Insert financial data
   ↓ Create filing records
   
5. Automation
   ↓ Schedule runs
   ↓ Monitor progress
   ↓ Handle errors
```

## 🚧 Future Enhancements

- [ ] PostgreSQL/TimescaleDB support for scaling
- [ ] Enhanced SEC API integration with filing discovery
- [ ] More comprehensive XBRL parsing
- [ ] Additional validation rules
- [ ] Export to CSV/Excel
- [ ] Email notifications for pipeline runs
- [ ] API endpoints for external access
- [ ] Advanced analytics and forecasting

## 📄 License

This project is provided as-is for educational and development purposes.

## 👥 Contributing

Contributions are welcome! Please feel free to submit issues or pull requests.

## 📞 Support

For issues or questions, please open an issue on the project repository.

---

**Note**: This is an MVP implementation. For production use, consider:
- Enhanced error handling and retry logic
- More robust SEC API integration
- Production-grade database (PostgreSQL with TimescaleDB)
- Comprehensive testing
- API rate limiting and caching
- Security best practices

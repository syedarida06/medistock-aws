# MediStock: Cloud-Based Medical Inventory Management & Automated Stock Monitoring System

MediStock is a cloud-native medical inventory web application built with **Python (Flask)**, **HTML/CSS**, and **AWS Cloud Services** (**Amazon EC2**, **Amazon DynamoDB**, **AWS IAM**, and **Amazon SNS**). It eliminates manual pharmacy record-keeping by providing real-time stock tracking, batch and expiry monitoring, role-based access control, and automated low-stock email alerts.

---

## Problem Statement & Solution

Hospitals and clinics relying on manual spreadsheets or paper registers face inaccurate stock counts, unnoticed medicine expirations, and sudden shortages. MediStock solves this with:

1. **Real-Time Inventory Dashboard:** Instant visibility of total medicines, total units, low-stock/out-of-stock items, and batches expiring within 30 days.
2. **Secure Authentication & RBAC:** Password hashing (`werkzeug.security`), Flask session management, and Role-Based Access Control (`Admin` vs `Pharmacist`).
3. **Full Medicine CRUD & Quick Stock Adjustments:** Track medicine name, category, batch number, manufacturer, quantity, unit, minimum threshold, and expiry date.
4. **Automated Low-Stock Email Alerts (Amazon SNS):** Automatically publishes an email notification via **Amazon SNS** whenever stock falls below its minimum threshold, plus an Admin-triggered full inventory & expiry audit.
5. **Cloud Storage & Hosting:** Stores users, medicines, and alert history in **Amazon DynamoDB**, secured via **AWS IAM Roles**, and hosted on **Amazon EC2**.

---

## Cloud Architecture

```text
[ User Browser ]
       │  HTTP (Port 5000 / 80)
       ▼
[ Amazon EC2 (Ubuntu + Gunicorn/Flask) ]
       │
       │  Authenticated via Attached IAM Role (No hardcoded keys!)
       ├──► [ Amazon DynamoDB ]  (MediStock_Users, MediStock_Medicines, MediStock_Alerts)
       └──► [ Amazon SNS ]       (Automated Low-Stock & Audit Email Alerts)
```

---

## Project Structure

```text
MediStock/
├── app.py                 # Flask application factory, routes, RBAC, and stock/audit logic
├── auth.py                # Password hashing, session helpers, login_required & role_required
├── config.py              # Environment configuration (.env loader)
├── setup_aws.py           # One-click script to create DynamoDB tables & SNS topic
├── services/
│   ├── __init__.py
│   └── storage.py         # AWSStorage (DynamoDB + SNS via boto3) & LocalStorage (offline testing)
├── templates/             # Jinja2 HTML templates (dashboard, inventory, alerts, users, auth)
├── static/
│   └── style.css          # Responsive healthcare dashboard UI
├── tests/
│   └── test_app.py        # Automated unit & integration tests
├── screenshots/           # Place project screenshots here for SkillWallet submission
├── .env.example           # Environment variable template
└── requirements.txt       # Python dependencies
```

---

## Step 1: Run & Test Locally (Laptop)

1. Open the `MediStock` folder in **VS Code** (or terminal).
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the app in Local Simulation Mode (default):
   ```bash
   python app.py
   ```
4. Open `http://127.0.0.1:5000` in your browser.
   - The **first user** you register automatically receives **Admin** privileges.
   - Any additional users default to **Pharmacist** (Admins can promote/manage roles under **Users & Roles**).

---

## Step 2: Set Up AWS Services (DynamoDB, SNS, IAM)

### Option A — Automatic Setup with `setup_aws.py`
If you have AWS CLI configured (`aws configure`) or an EC2 IAM Role attached:
```bash
python setup_aws.py --region us-east-1 --email your-email@example.com
```
Open your email inbox and click **Confirm subscription** in the AWS SNS email!

### Option B — Manual Setup in AWS Console
1. **Amazon DynamoDB** (same region, e.g. `us-east-1`):
   - Create table `MediStock_Users` with Partition Key `email` (String)
   - Create table `MediStock_Medicines` with Partition Key `medicine_id` (String)
   - Create table `MediStock_Alerts` with Partition Key `alert_id` (String)
2. **Amazon SNS**:
   - Create a Standard Topic named `MediStock-Alerts`
   - Create an **Email Subscription** with your email address and confirm it via your inbox
   - Copy the **Topic ARN**
3. **AWS IAM Role (Recommended for EC2)**:
   - Create an IAM Role for **EC2**
   - Attach permissions for DynamoDB (`AmazonDynamoDBFullAccess` or table-scoped policy) and SNS (`AmazonSNSFullAccess` or `sns:Publish`)

---

## Step 3: Deploy on Amazon EC2

1. Launch an **Ubuntu** EC2 instance (`t2.micro` / `t3.micro`).
2. Under **Advanced Details → IAM instance profile**, attach the EC2 IAM Role created above.
3. Configure the **Security Group** inbound rules:
   - `SSH (22)` from your IP
   - `Custom TCP (5000)` from `0.0.0.0/0` (or `HTTP (80)` if using Nginx)
4. Connect to your EC2 instance via SSH and run:
   ```bash
   sudo apt update && sudo apt install -y python3-pip python3-venv git
   git clone https://github.com/<your-username>/<your-repo>.git
   cd <your-repo>
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
5. Create `.env` from `.env.example`:
   ```bash
   cp .env.example .env
   nano .env
   ```
   Set:
   ```env
   SECRET_KEY=your-strong-random-secret
   STORAGE_MODE=aws
   AWS_REGION=us-east-1
   SNS_TOPIC_ARN=arn:aws:sns:us-east-1:123456789012:MediStock-Alerts
   ```
6. Start the production server with Gunicorn:
   ```bash
   gunicorn -w 2 -b 0.0.0.0:5000 "app:create_app()"
   ```
   *(To keep it running in the background after closing SSH: `nohup gunicorn -w 2 -b 0.0.0.0:5000 "app:create_app()" > medistock.log 2>&1 &`)*
7. Visit `http://<YOUR-EC2-PUBLIC-IP>:5000` in your browser!

---

## Running Automated Tests

```bash
python -m unittest discover -s tests -v
```

---

## SkillWallet (FutureSkills Prime) Submission Checklist

- [ ] Push this project to a **public GitHub repository** (remove any `.env` file before pushing; `.gitignore` already excludes it).
- [ ] Save screenshots of the Dashboard, Inventory, DynamoDB Tables, SNS Alert Email, and EC2 Instance inside `screenshots/`.
- [ ] Record a 3–5 minute demo video showing registration/login, adding & dispensing medicine, automated SNS alert email, DynamoDB records, and EC2 deployment.
- [ ] Submit the GitHub Repository URL and Video Demo URL (plus EC2 URL if requested) on **SkillWallet**.

# CodeArena – Online Code Judge Platform

**Course:** AI-Driven Software Development – PBL Project (Assignment 2: Almost Working Version)

## Group Members

| Name | Roll Number / SAP ID |
|---|---|
| Alishba Khan | 50553 |
| Hammad Tahir | 50483 |

## Project Description

A containerized web platform where teachers publish coding problems, students write
solutions in the browser, and a sandboxed execution engine runs the code against public
and hidden test cases and returns verdicts. An AI judge reviews each submission as a
second judge (correctness, code quality, hard-coded outputs), and the teacher has the
final say on marks.

## Tech Stack

- **Backend:** Django (Python)
- **Frontend:** Django templates + HTMX + Bootstrap, Monaco code editor
- **Database:** PostgreSQL
- **Queue / workers:** Celery + Redis
- **Code execution:** Piston (self-hosted, sandboxed)
- **AI judge:** LLM API (Groq/Gemini) with Pydantic validation
- **Email catcher:** Mailpit
- **Tests:** pytest-django, Playwright

## Supported Languages

_To be added._

## Setup and Run

# Setup and Run

## Prerequisites

Make sure you have the following installed:

* Docker Desktop
* Git

## 1. Configure Environment Variables

First, create your `.env` file by copying the example file.

**Windows (PowerShell):**

```powershell
Copy-Item .env.example .env
notepad .env
```

**Configure the following values in your `.env` file:**

| Variable | Description |
|---|---|
| `DJANGO_SECRET_KEY` | A long, random secret key |
| `POSTGRES_PASSWORD` | Your preferred PostgreSQL password |
| `ADMIN_EMAIL` | Your administrator email address |
| `ADMIN_PASSWORD` | Your administrator password |
| `SITE_URL` | `http://localhost:8000` |

### Generate Django Secret Key

Run the following command to generate a secure random key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

**Important:** Use the same PostgreSQL password in both `POSTGRES_PASSWORD` and `DATABASE_URL`.

**Security Note:** Never commit your `.env` file to GitHub. Make sure it is included in `.gitignore`.

You can verify this by running:

```bash
git status
```

Your `.env` file should not appear in the list of files to be committed.

## 2. Build and Start the Application

Open your terminal in the project root directory and execute the following commands in order.

**Step 1: Build Docker containers**

```bash
docker compose build
```

**Step 2: Start all services**

```bash
docker compose up -d
```

**Step 3: Apply database migrations**

```bash
docker compose exec web python manage.py migrate
```

**Step 4: Create the administrator account**

```bash
docker compose exec web python manage.py ensure_admin
```

## 3. Verify Application

Once all services are running, open the following URLs in your browser.

| Service | URL |
|---|---|
| Application Health Check | [http://localhost:8000/health](http://localhost:8000/health) |
| Admin Login | [http://localhost:8000/admin-login](http://localhost:8000/admin-login) |
| Mailpit (Email Testing) | [http://localhost:8025](http://localhost:8025) |

## 4. Useful Docker Commands

Here are some useful commands for managing your application:

**View running containers:**

```bash
docker compose ps
```

**View application logs:**

```bash
docker compose logs -f
```

**Stop all services:**

```bash
docker compose down
```

**Restart all services:**

```bash
docker compose restart
```

---

**You're all set!** Your application should now be running locally through Docker Desktop.

## Demo Accounts

_To be added (taken from `.env.example`)._
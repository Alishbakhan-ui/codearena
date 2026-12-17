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

Prerequisites: Docker Desktop

1. Create your .env

Copy-Item .env.example .env
notepad .env

Set these values:

DJANGO_SECRET_KEY: any long random string. Generate one with python -c "import secrets; print(secrets.token_urlsafe(50))"
POSTGRES_PASSWORD: your own password. Use the same password inside DATABASE_URL.
ADMIN_EMAIL and ADMIN_PASSWORD: your own
SITE_URL=http://localhost:8000

Never commit .env. Check that git status doesn't list it.

2. Start everything

docker compose build
docker compose up -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py ensure_admin

3. Verify

Health URL: http://localhost:8000/health
Admin URL: http://localhost:8000/admin-login
Mailpit: http://localhost:8025

## Demo Accounts

_To be added (taken from `.env.example`)._
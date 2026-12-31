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

- **Backend:** Django 5.2 (Python)
- **Frontend:** Django templates + Bootstrap 5, plain code editor (textarea)
- **Database:** PostgreSQL 16
- **Queue / workers:** Celery + Redis
- **Code execution:** our own Docker sandbox (one fresh locked-down container per test)
- **AI judge:** LLM API (Anthropic / Groq / Gemini) with Pydantic validation, versioned prompts in `app/judge/ai_judge/`
- **Email catcher:** Mailpit
- **Tests:** pytest-django

## Supported Languages

Python, C, C++

## Prerequisites

* Docker Desktop
* Git

## 1. Configure Environment Variables

**Windows (PowerShell):**

```powershell
Copy-Item .env.example .env
notepad .env
```

| Variable | Description |
|---|---|
| `DJANGO_SECRET_KEY` | A long, random secret key |
| `POSTGRES_PASSWORD` | Your preferred PostgreSQL password |
| `DATABASE_URL` | Must use the same password as `POSTGRES_PASSWORD` |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | The administrator account |
| `SEED_USER_PASSWORD` | Password for the demo teachers and students (must be strong) |
| `DOCKER_SOCKET_GID` | `0` on Docker Desktop (see the comment in `.env.example`) |
| `SITE_URL` | `http://localhost:8000` |

Generate a secret key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

**Security:** never commit `.env`. Check with `git status` that it is not listed.

## 2. Build and Start

```bash
docker compose build
docker compose --profile runners build runner-python runner-gcc
docker compose up -d
docker compose exec web python manage.py migrate
```

The second command builds the sandbox images used to run student code.

## 3. Load Demo Data

```bash
docker compose exec web python manage.py seed
```

This creates the admin, 2 teachers, 10 students, 10 problems (2 public + 8 hidden
tests each) and one sample test. It prints the test's access code. The command is safe
to run again. Use `--essentials` to create only the admin account.

## 4. Verify

| Service | URL |
|---|---|
| Health check | [http://localhost:8000/health](http://localhost:8000/health) |
| Admin login | [http://localhost:8000/admin-login](http://localhost:8000/admin-login) |
| Mailpit (emails) | [http://localhost:8025](http://localhost:8025) |

## Demo Accounts

Passwords come from your own `.env`; none are stored in the repository.

| Role | Email | Password |
|---|---|---|
| Admin | `ADMIN_EMAIL` | `ADMIN_PASSWORD` |
| Teachers | `teacher1@codearena.local`, `teacher2@codearena.local` | `SEED_USER_PASSWORD` |
| Students | `student01@codearena.local` … `student10@codearena.local` | `SEED_USER_PASSWORD` |

Students join the sample test with the access code printed by `seed`.

## Running the Tests

```bash
docker compose exec web python -m pytest -p no:cacheprovider
docker compose exec worker python -m pytest tests/test_sandbox.py -v -p no:cacheprovider
```

The second command runs the sandbox/malicious-code tests (they need Docker and the runner images).
After adding files, rebuild first: `docker compose up -d --build`.

## Useful Docker Commands

```bash
docker compose ps          # running containers
docker compose logs -f     # live logs
docker compose down        # stop everything
docker compose down -v     # stop and delete the database
```

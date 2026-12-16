# CodeArena – Online Code Judge Platform

**Course:** AI-Driven Software Development – PBL Project (Assignment 2: Almost Working Version)

## Group Members

| Name | Roll Number / SAP ID |
|---|---|
| Alishba Khan | 50553 |
| Hammad Tahir | _[roll number to be added]_ |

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

_Commands to start, migrate, seed and test will be added here._

## Demo Accounts

_To be added (taken from `.env.example`)._
LLM Service – Multi-Provider AI Backend

A FastAPI-based LLM service that integrates Google Gemini, Groq, and NVIDIA models through a unified API. It provides streaming chat responses, structured information extraction, automatic provider fallback, and response caching.

Project Links

Resource

Link

GitHub Repository

LLM Service – GitHub

Live Backend (Render)

https://llm-service-be68.onrender.com

API Documentation

Swagger UI

Frontend (Vercel)

https://llm-service-beta.vercel.app

Features

Multi-Provider Integration: Supports Google Gemini, Groq, and NVIDIA.

Streaming Chat: Streams AI-generated responses through the /chat endpoint.

Structured Extraction: Extracts information such as names, amounts, dates, and currencies from unstructured text using /extract.

Automatic Provider Fallback: Tries Gemini first, followed by Groq and NVIDIA if a provider fails.

Response Caching: Stores previous responses to reduce repeated API calls, latency, and token usage.

Health Monitoring: Provides an endpoint to check service status, provider configuration, and cache health.

Docker Support: Includes a Dockerfile for containerized execution.

Web Interface: Provides an optional React-based chat interface deployed on Vercel.

Tech Stack

Component

Technology

Backend

Python, FastAPI

AI Providers

Google Gemini, Groq, NVIDIA

HTTP Client

HTTPX

Frontend

React, Vite

Containerization

Docker

Deployment

Render, Vercel

Project Structure

llm-service/
├── backend/
│   ├── main.py
│   ├── providers.py
│   ├── router.py
│   ├── cache.py
│   ├── config.py
│   ├── schemas.py
│   ├── benchmark.py
│   ├── diagnose.py
│   ├── requirements.txt
│   ├── Dockerfile
│   └── tests/
│
├── frontend/
│   ├── src/
│   ├── public/
│   ├── package.json
│   └── vite.config.js
│
├── docker-compose.yml
├── render.yaml
├── README.md
└── .gitignore

API Endpoints

1. POST /chat

Accepts a user message and returns an AI-generated response. Supports streaming responses.

Example request:

{
  "message": "What is artificial intelligence?",
  "stream": false
}

2. POST /extract

Extracts structured information from unstructured text.

Example request:

{
  "text": "Rahul paid 500 rupees on 3 Dec"
}

Example extracted data:

{
  "name": "Rahul",
  "amount": 500,
  "date": "3 Dec",
  "currency": "INR"
}

3. GET /health

Checks backend status, configured providers, and cache health.

4. GET /docs

Provides interactive API documentation through Swagger UI.

Live API Documentation: https://llm-service-be68.onrender.com/docs

Provider Fallback Mechanism

The service follows this provider priority:

Gemini – Primary provider.

Groq – First fallback if Gemini fails.

NVIDIA – Final fallback if Groq also fails.

If a provider encounters an error, the router automatically attempts the next available configured provider.

This mechanism improves reliability by reducing dependency on a single AI provider.

Response Caching

The service caches previously generated responses.

Repeated requests can return cached responses.

Reduces unnecessary API calls.

Helps minimize token consumption and response latency.

Configured with a maximum of 1,000 entries and a 3,600-second TTL.

Model Latency Comparison

The following benchmark was conducted using five runs per provider.

Provider

Model

Runs

Success

Avg TTFT (s)

Avg Total (s)

Min Total (s)

Max Total (s)

Gemini

gemini-3.5-flash-lite

5

5/5

0.75

1.04

0.67

1.26

Groq

openai/gpt-oss-20b

5

5/5

0.60

0.69

0.62

0.86

NVIDIA

nvidia/nemotron-3.5-lightning-30b-a3b

5

5/5

7.87

8.45

7.76

9.55

Understanding the Metrics

TTFT (Time to First Token): Time taken from sending a request until the first response token is received.

Total Response Time: Time taken to receive the complete response.

Average TTFT: Average first-token latency across five runs.

Average Total: Average complete response time across five runs.

Minimum Total: Lowest complete response time recorded.

Maximum Total: Highest complete response time recorded.

Success: Number of successful requests out of five attempts.

Benchmark Observations

Groq recorded the lowest average TTFT and total response time in this benchmark.

Gemini delivered responses with an average total time of 1.04 seconds.

NVIDIA had a higher response time in this particular test.

All three providers completed all five benchmark requests successfully.

These results represent one benchmark session. Actual latency may vary depending on network conditions, provider load, and model availability.

To run the benchmark again:

cd backend
python benchmark.py

Raw benchmark results are saved to benchmark_results.json.

Local Setup

Prerequisites

Python 3.11

Node.js and npm (for the frontend)

API keys for the supported AI providers

Backend Setup

Clone the repository:

git clone https://github.com/Kavinayaa1020/llm-service.git
cd llm-service/backend

Create and activate a virtual environment:

python -m venv .venv

Windows PowerShell:

.\.venv\Scripts\Activate.ps1

Install dependencies:

python -m pip install -r requirements.txt

Create the environment file:

Copy-Item .env.example .env

Add your provider API keys and model configuration to backend/.env.

Start the backend:

uvicorn main:app --reload --port 8000

Backend URL:

http://localhost:8000

Swagger documentation:

http://localhost:8000/docs

Frontend Setup

Open another terminal from the project root:

cd frontend
npm install

Configure the frontend API URL in frontend/.env.development:

VITE_API_URL=http://localhost:8000

Start the frontend:

npm run dev

Docker

Build the backend Docker image:

cd backend
docker build -t llm-service .

Run the container:

docker run -p 8000:8000 --env-file .env llm-service

The backend will be accessible at:

http://localhost:8000

Render Deployment

The FastAPI backend is deployed on Render as a Web Service.

Deployment Details

Setting

Value

Platform

Render

Root Directory

backend

Runtime

Python

Build Command

pip install -r requirements.txt

Start Command

uvicorn main:app --host 0.0.0.0 --port $PORT

Configure the required provider API keys in Render's Environment Variables section.

Live Backend: https://llm-service-be68.onrender.com

API Documentation: https://llm-service-be68.onrender.com/docs

The free Render service may sleep after inactivity. The first request after sleeping can take longer while the service wakes up.

Frontend Deployment – Vercel

The React frontend is deployed separately on Vercel and communicates with the FastAPI backend hosted on Render.

Deployment Details

Platform: Vercel

Root Directory: frontend

Environment Variable: VITE_API_URL

Environment Variable Value: https://llm-service-be68.onrender.com

The backend CORS configuration allows the deployed frontend origin:

https://llm-service-beta.vercel.app

Provider API keys are stored securely on the backend and are never exposed in the frontend.

Live Frontend: https://llm-service-beta.vercel.app

Security

Never commit API keys or private credentials to GitHub.

Store provider API keys in environment variables.

Keep AI provider credentials exclusively on the backend.

Configure CORS to allow only the required frontend origin.

Author

Kavinayaa V.

GitHub: https://github.com/Kavinayaa1020

Built as part of C3 Labs – AI Engineering, Lab 1: Build Your LLM Service (Milestone M1).

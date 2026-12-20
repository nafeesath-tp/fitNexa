# Use Python 3.13
FROM python:3.13-slim

# Prevent Python from creating cache files
ENV PYTHONDONTWRITEBYTECODE=1

# Show Python output immediately
ENV PYTHONUNBUFFERED=1

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend project files
COPY . .

# Expose Django port
EXPOSE 8000

# Start Django using Daphne (ASGI)
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "fitNexa.asgi:application"]
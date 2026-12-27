FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY constraints ./constraints
COPY src ./src
# Runtime only: the project WITHOUT its dev extra (no pytest / mypy / ruff /
# Playwright in the image). The constraints file installs nothing by itself;
# it pins the runtime dependencies to the versions the verification gates ran
# against (docs/verification.md, "Pinned verification environment").
RUN pip install --no-cache-dir -e . -c constraints/verify-py312.txt
EXPOSE 8000
CMD ["uvicorn", "minegen.main:app", "--host", "0.0.0.0", "--port", "8000"]

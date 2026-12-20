FROM python:3.11-slim
WORKDIR /bench
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY examples ./examples
RUN pip install --no-cache-dir ".[test]" && mkdir reports && chown -R 10001:10001 reports examples
USER 10001:10001
ENTRYPOINT ["python", "-m", "agent_qa_bench"]
CMD ["gate"]

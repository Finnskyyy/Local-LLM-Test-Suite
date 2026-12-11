FROM python:3.11-slim
WORKDIR /grader
RUN pip install --no-cache-dir numpy==1.26.4
ADD https://raw.githubusercontent.com/LiveCodeBench/LiveCodeBench/28fef95ea8c9f7a547c8329f2cd3d32b92c1fa24/lcb_runner/evaluation/testing_util.py /grader/testing_util.py
RUN echo "b7cb6a8a69807bb868150a61742e25d7bb5328bbe01d514471b6ec43c9fa9ed2  testing_util.py" | sha256sum -c - && chmod 444 testing_util.py
COPY livecode.py .
ENV OPENBLAS_NUM_THREADS=1
USER 65534:65534
ENTRYPOINT ["python", "-B", "livecode.py"]


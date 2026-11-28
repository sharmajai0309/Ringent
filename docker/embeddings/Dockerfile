FROM python:3.12-slim
RUN pip install --no-cache-dir fastembed==0.7.3
ENV EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
# In the image, so starting the service needs no download.
RUN python -c "import os; from fastembed import TextEmbedding; TextEmbedding(os.environ['EMBEDDING_MODEL'], cache_dir='/models')"
COPY server.py /server.py
EXPOSE 8020
CMD ["python", "/server.py"]

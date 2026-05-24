"""
AIOps Engine — Vector Store Service
ChromaDB-backed semantic search over past incidents and runbooks.
Enables similarity search to find past incidents matching current situation.
"""

import logging
from typing import Any, Dict, List, Optional

import chromadb
from chromadb.config import Settings as ChromaSettings
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import OpenAIEmbeddings
from langchain_community.embeddings import OllamaEmbeddings

from app.core.config import settings

logger = logging.getLogger(__name__)


class VectorStoreService:
    """
    Manages two ChromaDB collections:
    1. incidents — past incident records for similarity search
    2. runbooks  — operational runbooks for automated retrieval
    """

    def __init__(self):
        self._client: Optional[chromadb.AsyncHttpClient] = None
        self._incidents_collection = None
        self._runbooks_collection = None
        self._embeddings = None

    async def initialize(self):
        """Connect to ChromaDB and ensure collections exist."""
        try:
            self._client = chromadb.HttpClient(
                host=settings.CHROMA_HOST,
                port=settings.CHROMA_PORT,
                settings=ChromaSettings(anonymized_telemetry=False),
            )

            # Initialize embeddings
            if settings.LLM_PROVIDER == "openai":
                self._embeddings = OpenAIEmbeddings(
                    openai_api_key=settings.OPENAI_API_KEY,
                    model="text-embedding-3-small",
                )
            else:
                self._embeddings = OllamaEmbeddings(
                    base_url=settings.OLLAMA_BASE_URL,
                    model="nomic-embed-text",
                )

            # Get or create collections
            self._incidents_collection = self._client.get_or_create_collection(
                name=settings.CHROMA_COLLECTION_INCIDENTS,
                metadata={"description": "Past incident records for similarity search"},
            )
            self._runbooks_collection = self._client.get_or_create_collection(
                name=settings.CHROMA_COLLECTION_RUNBOOKS,
                metadata={"description": "Operational runbooks for incident response"},
            )

            logger.info(
                f"Vector store initialized. "
                f"Incidents: {self._incidents_collection.count()}, "
                f"Runbooks: {self._runbooks_collection.count()}"
            )

            # Autoload local runbooks on startup
            await self._load_local_runbooks()

        except Exception as e:
            # Graceful degradation — vector search is non-critical
            logger.warning(f"ChromaDB unavailable: {e}. Similarity search disabled.")

    async def store_incident(
        self,
        incident_id: str,
        incident_text: str,
        metadata: Dict[str, Any],
    ):
        """Store an incident in the vector store for future similarity search."""
        if not self._incidents_collection or not self._embeddings:
            return

        try:
            embedding = await self._get_embedding(incident_text)
            self._incidents_collection.add(
                ids=[incident_id],
                embeddings=[embedding],
                documents=[incident_text],
                metadatas=[{
                    k: str(v) for k, v in metadata.items()
                    if isinstance(v, (str, int, float, bool))
                }],
            )
            logger.debug(f"Stored incident {incident_id} in vector store")
        except Exception as e:
            logger.warning(f"Failed to store incident in vector store: {e}")

    async def find_similar_incidents(
        self,
        query: str,
        n_results: int = 5,
        filter_service: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Find semantically similar past incidents.
        Used to provide historical context during RCA.
        """
        if not self._incidents_collection or not self._embeddings:
            return []

        try:
            embedding = await self._get_embedding(query)

            where_filter = None
            if filter_service:
                where_filter = {"service": filter_service}

            results = self._incidents_collection.query(
                query_embeddings=[embedding],
                n_results=min(n_results, self._incidents_collection.count()),
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )

            similar = []
            if results["ids"] and results["ids"][0]:
                for i, doc_id in enumerate(results["ids"][0]):
                    distance = results["distances"][0][i]
                    # Convert distance to similarity score (lower distance = more similar)
                    similarity = max(0.0, 1.0 - distance)
                    similar.append({
                        "incident_id": doc_id,
                        "similarity": round(similarity, 3),
                        "summary": results["documents"][0][i][:200],
                        "metadata": results["metadatas"][0][i],
                    })

            return sorted(similar, key=lambda x: x["similarity"], reverse=True)

        except Exception as e:
            logger.warning(f"Similarity search failed: {e}")
            return []

    async def get_relevant_runbooks(
        self, incident_description: str, n_results: int = 3
    ) -> List[Dict[str, Any]]:
        """
        Retrieve relevant runbooks for an incident using semantic search.
        Runbooks are pre-loaded at startup from docs/runbooks/.
        """
        if not self._runbooks_collection or not self._embeddings:
            return []

        try:
            embedding = await self._get_embedding(incident_description)
            results = self._runbooks_collection.query(
                query_embeddings=[embedding],
                n_results=min(n_results, max(1, self._runbooks_collection.count())),
                include=["documents", "metadatas", "distances"],
            )

            runbooks = []
            if results["ids"] and results["ids"][0]:
                for i, doc_id in enumerate(results["ids"][0]):
                    runbooks.append({
                        "runbook_id": doc_id,
                        "relevance": round(max(0.0, 1.0 - results["distances"][0][i]), 3),
                        "content_preview": results["documents"][0][i][:500],
                        "metadata": results["metadatas"][0][i],
                    })
            return runbooks

        except Exception as e:
            logger.warning(f"Runbook search failed: {e}")
            return []

    async def _load_local_runbooks(self):
        """Asynchronously load runbooks from docs/runbooks/*.md if collection is empty."""
        if not self._runbooks_collection or not self._embeddings:
            return

        try:
            if self._runbooks_collection.count() > 0:
                logger.info("Runbooks already populated in ChromaDB — skipping autoload")
                return

            import os
            potential_paths = [
                "/app/docs/runbooks",
                "docs/runbooks",
                "../../docs/runbooks",
                "../docs/runbooks",
                "../../../docs/runbooks"
            ]

            runbook_dir = None
            for p in potential_paths:
                if os.path.exists(p) and os.path.isdir(p):
                    runbook_dir = p
                    break

            # Fallback mock runbooks in case no directories are accessible
            fallback_runbooks = {
                "deployment-guide": (
                    "# Runbook: Deployment Guide\n\n"
                    "## Emergency Rollback sematics\n"
                    "Use ArgoCD app rollback or kubectl rollout undo deployment/service.\n"
                    "Always revert the git commit first to ensure GitOps state is synced.\n"
                ),
                "incident-response": (
                    "# Runbook: Incident Response\n\n"
                    "## CrashLoopBackOff Recovery Protocol\n"
                    "1. Fetch recent deployment logs using Loki or Kubectl.\n"
                    "2. If caused by a bad release, execute rollback_deployment.\n"
                    "3. Quarantine pod if security alerts are triggered.\n"
                )
            }

            if not runbook_dir:
                logger.info("Docs directory not found; populating vector store with fallback mock runbooks")
                for name, content in fallback_runbooks.items():
                    runbook_id = f"runbook-{name}"
                    embedding = await self._get_embedding(content)
                    self._runbooks_collection.add(
                        ids=[runbook_id],
                        embeddings=[embedding],
                        documents=[content],
                        metadatas=[{"source": f"{name}.md", "title": name.replace("-", " ").title()}]
                    )
                return

            logger.info(f"Loading local runbooks from {runbook_dir}...")
            for filename in os.listdir(runbook_dir):
                if filename.endswith(".md"):
                    file_path = os.path.join(runbook_dir, filename)
                    with open(file_path, "r", encoding="utf-8") as f:
                        content = f.read()

                    runbook_id = f"runbook-{filename.lower().replace('.md', '')}"
                    embedding = await self._get_embedding(content)
                    self._runbooks_collection.add(
                        ids=[runbook_id],
                        embeddings=[embedding],
                        documents=[content],
                        metadatas=[{"source": filename, "title": filename.replace(".md", "").replace("_", " ").title()}]
                    )
            
            logger.info(f"Successfully loaded runbooks into ChromaDB. Count: {self._runbooks_collection.count()}")

        except Exception as e:
            logger.warning(f"Failed to autoload runbooks: {e}")

    async def _get_embedding(self, text: str) -> List[float]:
        """Get embedding vector for text."""
        if hasattr(self._embeddings, 'aembed_query'):
            return await self._embeddings.aembed_query(text)
        return self._embeddings.embed_query(text)

    async def close(self):
        """Cleanup resources."""
        logger.info("Vector store connection closed")

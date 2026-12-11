# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
Embedding 客户端抽象层。

提供：
- EmbeddingClient (ABC)
- LocalSentenceTransformerClient - 本地 sentence-transformers 模型
- OpenAIEmbeddingClient - OpenAI 兼容 API（支持 OpenAI、DeepSeek、阿里云等）
- create_embedding_client() 工厂函数
"""

from .client import EmbeddingClient
from .factory import create_embedding_client
from .local import LocalSentenceTransformerClient
from .openai_client import OpenAIEmbeddingClient

__all__ = ["EmbeddingClient", "LocalSentenceTransformerClient", "OpenAIEmbeddingClient", "create_embedding_client"]

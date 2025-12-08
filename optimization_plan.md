# RepoMaster Optimization Plan

## Executive Summary

This document outlines recommended optimizations for the RepoMaster multi-agent system based on a comprehensive codebase analysis. The plan addresses critical architectural, performance, scalability, and security concerns while maintaining backward compatibility where possible.

---

## 1. Database & Storage Layer Optimization

### Current State
- **Storage:** File-based persistence using `joblib` binary serialization
- **Location:** `data/` directory with files like `{user_id}_{chat_id}_messages`
- **Issues:**
  - No concurrent access control
  - No ACID guarantees
  - Poor scalability (one file per chat)
  - No query optimization
  - Difficult backup/recovery

### Recommended Changes

#### Priority 1: Migrate to SQLite (Short-term)
**Rationale:** Minimal setup, serverless, ACID compliance, supports concurrent reads

**Implementation:**
```python
# New file: src/storage/database.py
import sqlite3
from contextlib import contextmanager

class ChatDatabase:
    def __init__(self, db_path='data/repomaster.db'):
        self.db_path = db_path
        self._initialize_schema()

    def _initialize_schema(self):
        """Create tables if not exists"""
        with self.get_connection() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS chats (
                    chat_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    agent_mode TEXT DEFAULT 'unified',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                );

                CREATE TABLE IF NOT EXISTS messages (
                    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sender_name TEXT,
                    receiver_name TEXT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    metadata JSON,
                    FOREIGN KEY (chat_id) REFERENCES chats(chat_id)
                );

                CREATE INDEX IF NOT EXISTS idx_messages_chat_id ON messages(chat_id);
                CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp);
                CREATE INDEX IF NOT EXISTS idx_chats_user_id ON chats(user_id);
            ''')

    @contextmanager
    def get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
```

**Migration Strategy:**
1. Create `src/storage/migration.py` to convert existing joblib files
2. Run migration script to populate SQLite from existing `data/` files
3. Add feature flag in `configs/mode_config.py`: `USE_SQLITE = True`
4. Implement adapter pattern in `src/storage/storage_adapter.py` to support both backends
5. Deprecate joblib storage after 2 release cycles

**Effort:** 2-3 days
**Impact:** High - Enables multi-user, better data integrity

---

#### Priority 2: Migrate to PostgreSQL (Long-term)
**When:** Production deployment with >100 concurrent users

**Benefits:**
- Full ACID compliance
- Advanced indexing (GIN for JSON, full-text search)
- Connection pooling
- Horizontal scaling with read replicas
- Built-in backup/replication

**Implementation:**
```python
# configs/database_config.py
DATABASE_CONFIG = {
    'development': {
        'engine': 'sqlite',
        'path': 'data/repomaster.db'
    },
    'production': {
        'engine': 'postgresql',
        'host': os.getenv('DB_HOST', 'localhost'),
        'port': int(os.getenv('DB_PORT', 5432)),
        'database': os.getenv('DB_NAME', 'repomaster'),
        'user': os.getenv('DB_USER'),
        'password': os.getenv('DB_PASSWORD'),
        'pool_size': 20,
        'max_overflow': 10
    }
}
```

**Use SQLAlchemy ORM:**
```python
# src/storage/models.py
from sqlalchemy import create_engine, Column, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship, sessionmaker

Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    user_id = Column(String, primary_key=True)
    username = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    created_at = Column(DateTime, server_default='now()')
    chats = relationship('Chat', back_populates='user', cascade='all, delete-orphan')

class Chat(Base):
    __tablename__ = 'chats'
    chat_id = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey('users.user_id'), nullable=False)
    title = Column(String, nullable=False)
    agent_mode = Column(String, default='unified')
    created_at = Column(DateTime, server_default='now()')
    updated_at = Column(DateTime, onupdate='now()')
    user = relationship('User', back_populates='chats')
    messages = relationship('Message', back_populates='chat', cascade='all, delete-orphan')

class Message(Base):
    __tablename__ = 'messages'
    message_id = Column(Integer, primary_key=True, autoincrement=True)
    chat_id = Column(String, ForeignKey('chats.chat_id'), nullable=False, index=True)
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    sender_name = Column(String)
    receiver_name = Column(String)
    timestamp = Column(DateTime, server_default='now()', index=True)
    metadata = Column(JSON)
    chat = relationship('Chat', back_populates='messages')
```

**Effort:** 1 week
**Impact:** Critical for production scalability

---

#### Priority 3: Add Caching Layer
**Implement Redis for:**
- Session state caching
- Recent chat history (last 50 messages)
- User authentication tokens
- Agent tool results (search results, web browsing cache)

```python
# src/storage/cache_manager.py
import redis
import json
from typing import Optional, List, Dict

class CacheManager:
    def __init__(self, redis_url='redis://localhost:6379/0'):
        self.redis = redis.from_url(redis_url, decode_responses=True)
        self.default_ttl = 3600  # 1 hour

    def cache_chat_messages(self, chat_id: str, messages: List[Dict], ttl: int = None):
        """Cache recent chat messages"""
        key = f"chat:{chat_id}:messages"
        self.redis.setex(key, ttl or self.default_ttl, json.dumps(messages))

    def get_cached_messages(self, chat_id: str) -> Optional[List[Dict]]:
        """Retrieve cached messages"""
        key = f"chat:{chat_id}:messages"
        data = self.redis.get(key)
        return json.loads(data) if data else None

    def cache_search_result(self, query: str, results: Dict, ttl: int = 900):
        """Cache web search results (15 min TTL)"""
        key = f"search:{hash(query)}"
        self.redis.setex(key, ttl, json.dumps(results))

    def invalidate_chat(self, chat_id: str):
        """Clear chat cache on new message"""
        self.redis.delete(f"chat:{chat_id}:messages")
```

**Integration Point:** `src/frontend/call_agent.py:AgentCaller.create_chat_completion()`

**Effort:** 2 days
**Impact:** Medium - 50-70% reduction in database queries

---

## 2. Agent Architecture Optimization

### Current State
- 3 main agents (Scheduler, User Proxy, Deep Search)
- Sequential tool execution in some cases
- No result caching between iterations
- Token optimization done manually

### Recommended Changes

#### Priority 1: Implement Agent Result Caching
**Problem:** Repeated web searches and repository queries in multi-turn conversations

**Solution:**
```python
# src/services/agents/agent_cache.py
from functools import lru_cache
import hashlib

class AgentToolCache:
    def __init__(self, cache_manager):
        self.cache = cache_manager

    def cached_tool_call(self, tool_name: str, **kwargs):
        """Cache expensive tool calls"""
        cache_key = self._generate_cache_key(tool_name, kwargs)

        # Check cache first
        cached_result = self.cache.redis.get(cache_key)
        if cached_result:
            return json.loads(cached_result)

        # Execute tool
        tool_fn = self._get_tool_function(tool_name)
        result = tool_fn(**kwargs)

        # Cache result (TTL based on tool type)
        ttl = self._get_ttl_for_tool(tool_name)
        self.cache.redis.setex(cache_key, ttl, json.dumps(result))

        return result

    def _get_ttl_for_tool(self, tool_name: str) -> int:
        """Different TTLs for different tools"""
        ttl_map = {
            'web_search': 900,        # 15 minutes
            'browsing': 1800,         # 30 minutes
            'github_repo_search': 3600,  # 1 hour
            'run_repository_agent': 0   # Don't cache code execution
        }
        return ttl_map.get(tool_name, 600)
```

**Effort:** 1 day
**Impact:** High - Reduces redundant API calls, faster responses

---

#### Priority 2: Parallel Tool Execution
**Current:** Sequential execution in `src/core/agent_scheduler.py`

**Optimize:**
```python
# src/core/agent_scheduler.py - Enhanced version
import asyncio
from typing import List, Dict, Any

class ParallelToolExecutor:
    @staticmethod
    async def execute_parallel_tools(tools: List[Dict[str, Any]]) -> List[Any]:
        """Execute multiple independent tools concurrently"""
        tasks = []
        for tool_config in tools:
            tool_name = tool_config['name']
            tool_args = tool_config['args']
            tasks.append(asyncio.create_task(
                ParallelToolExecutor._execute_single_tool(tool_name, tool_args)
            ))

        return await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    async def _execute_single_tool(tool_name: str, args: Dict) -> Any:
        """Execute single tool asynchronously"""
        from src.services.agents.agent_tool_library import AgentToolLibrary
        tool_fn = AgentToolLibrary.get_tool(tool_name)

        # If tool is already async, await directly
        if asyncio.iscoroutinefunction(tool_fn):
            return await tool_fn(**args)

        # Otherwise, run in executor to avoid blocking
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, lambda: tool_fn(**args))

# Usage in scheduler agent's system prompt:
"""
When you need to execute multiple INDEPENDENT tools (e.g., search multiple sources),
use parallel_tool_execution with format:
{
    "parallel_tools": [
        {"name": "web_search", "args": {"query": "GPU prices"}},
        {"name": "github_repo_search", "args": {"query": "ML frameworks"}}
    ]
}
"""
```

**Effort:** 3 days
**Impact:** High - 40-60% faster multi-tool operations

---

#### Priority 3: Smart Context Window Management
**Problem:** Manual token counting and truncation in `deep_search_agent.py:435`

**Solution:**
```python
# src/services/agents/context_optimizer.py
import tiktoken
from typing import List, Dict

class ContextWindowOptimizer:
    def __init__(self, model_name: str = "gpt-4", max_tokens: int = 8000):
        self.encoder = tiktoken.encoding_for_model(model_name)
        self.max_tokens = max_tokens
        self.reserved_tokens = 1000  # For response

    def optimize_message_history(
        self,
        messages: List[Dict],
        strategy: str = 'sliding_window'
    ) -> List[Dict]:
        """
        Optimize message history to fit context window

        Strategies:
        - sliding_window: Keep most recent messages
        - summary: Summarize old messages with LLM
        - hierarchical: Keep system + first/last N + important middle
        """
        current_tokens = self._count_tokens(messages)

        if current_tokens <= self.max_tokens - self.reserved_tokens:
            return messages

        if strategy == 'sliding_window':
            return self._sliding_window_optimize(messages)
        elif strategy == 'summary':
            return self._summary_optimize(messages)
        elif strategy == 'hierarchical':
            return self._hierarchical_optimize(messages)

    def _sliding_window_optimize(self, messages: List[Dict]) -> List[Dict]:
        """Keep system message + recent messages within limit"""
        system_msgs = [m for m in messages if m.get('role') == 'system']
        other_msgs = [m for m in messages if m.get('role') != 'system']

        optimized = system_msgs.copy()
        token_count = self._count_tokens(optimized)

        # Add messages from most recent backwards
        for msg in reversed(other_msgs):
            msg_tokens = self._count_tokens([msg])
            if token_count + msg_tokens > self.max_tokens - self.reserved_tokens:
                break
            optimized.insert(len(system_msgs), msg)
            token_count += msg_tokens

        return optimized

    def _count_tokens(self, messages: List[Dict]) -> int:
        """Count tokens in message list"""
        total = 0
        for msg in messages:
            content = msg.get('content', '')
            total += len(self.encoder.encode(str(content)))
        return total
```

**Integration:** Replace manual token counting in:
- `src/services/agents/deep_search_agent.py:196-220`
- `src/services/agents/agent_tool_library.py:150-170`

**Effort:** 2 days
**Impact:** Medium - Better context utilization, fewer truncation errors

---

## 3. Performance Optimization

### Current State
- Synchronous file I/O operations
- No request batching
- Inefficient message replay on UI refresh
- Large message objects stored in session state

### Recommended Changes

#### Priority 1: Async File Operations
**Replace synchronous joblib with async I/O:**

```python
# src/storage/async_storage.py
import aiofiles
import pickle
import asyncio
from pathlib import Path

class AsyncFileStorage:
    @staticmethod
    async def save_messages(file_path: str, messages: List[Dict]):
        """Async save messages"""
        async with aiofiles.open(file_path, 'wb') as f:
            await f.write(pickle.dumps(messages))

    @staticmethod
    async def load_messages(file_path: str) -> List[Dict]:
        """Async load messages"""
        try:
            async with aiofiles.open(file_path, 'rb') as f:
                data = await f.read()
                return pickle.loads(data)
        except FileNotFoundError:
            return []

    @staticmethod
    async def batch_save(operations: List[Dict]):
        """Batch save multiple files concurrently"""
        tasks = []
        for op in operations:
            tasks.append(AsyncFileStorage.save_messages(
                op['file_path'],
                op['data']
            ))
        await asyncio.gather(*tasks)
```

**Effort:** 1 day
**Impact:** Medium - 30-40% faster file operations

---

#### Priority 2: Message Pagination
**Problem:** Loading entire chat history on every page load

**Solution:**
```python
# src/frontend/call_agent.py
class PaginatedChatLoader:
    PAGE_SIZE = 50

    @staticmethod
    def load_messages_paginated(
        user_id: str,
        chat_id: str,
        page: int = 1,
        page_size: int = PAGE_SIZE
    ) -> Dict:
        """Load messages with pagination"""
        # With SQLite
        with ChatDatabase().get_connection() as conn:
            offset = (page - 1) * page_size
            cursor = conn.execute(
                '''
                SELECT * FROM messages
                WHERE chat_id = ?
                ORDER BY timestamp ASC
                LIMIT ? OFFSET ?
                ''',
                (chat_id, page_size, offset)
            )
            messages = [dict(row) for row in cursor.fetchall()]

            # Get total count
            total = conn.execute(
                'SELECT COUNT(*) FROM messages WHERE chat_id = ?',
                (chat_id,)
            ).fetchone()[0]

        return {
            'messages': messages,
            'page': page,
            'page_size': page_size,
            'total_messages': total,
            'total_pages': (total + page_size - 1) // page_size
        }
```

**UI Implementation:**
```python
# src/frontend/app_autogen_enhanced.py
def render_paginated_chat():
    if 'current_page' not in st.session_state:
        st.session_state.current_page = 1

    result = PaginatedChatLoader.load_messages_paginated(
        user_id, chat_id, st.session_state.current_page
    )

    # Show messages
    for msg in result['messages']:
        render_message(msg)

    # Pagination controls
    col1, col2, col3 = st.columns([1, 2, 1])
    with col1:
        if st.button('Previous') and result['page'] > 1:
            st.session_state.current_page -= 1
            st.rerun()
    with col2:
        st.write(f"Page {result['page']} of {result['total_pages']}")
    with col3:
        if st.button('Next') and result['page'] < result['total_pages']:
            st.session_state.current_page += 1
            st.rerun()
```

**Effort:** 1 day
**Impact:** High - Loads large chats instantly

---

#### Priority 3: Lazy Loading for UI Components
**Optimize:** `src/frontend/app_autogen_enhanced.py:555-561`

```python
# Only render visible messages (virtual scrolling)
from streamlit_javascript import st_javascript

def render_virtualized_messages(messages: List[Dict], viewport_height: int = 800):
    """Only render messages in viewport"""
    scroll_position = st_javascript("window.pageYOffset") or 0

    # Calculate visible range
    message_height = 100  # Average message height in pixels
    start_idx = max(0, int(scroll_position / message_height) - 5)
    end_idx = min(len(messages), int((scroll_position + viewport_height) / message_height) + 5)

    # Render only visible + buffer
    for i in range(start_idx, end_idx):
        render_message(messages[i])
```

**Effort:** 2 days
**Impact:** Medium - Smooth scrolling for 1000+ message chats

---

## 4. Security Enhancements

### Current Issues
- Passwords hashed with SHA256 (not salted)
- No rate limiting
- No input sanitization
- API keys in environment files
- No audit logging

### Recommended Changes

#### Priority 1: Upgrade Password Security
**Replace:** `src/frontend/auth_utils.py:16-17`

```python
# Use bcrypt with salting
import bcrypt

def hash_password(password: str) -> str:
    """Hash password with bcrypt (auto-salted)"""
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    """Verify password against hash"""
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))

# Migration function
def migrate_existing_passwords():
    """One-time migration from SHA256 to bcrypt"""
    users = load_users()
    for username, old_hash in users.items():
        # Force password reset or use temporary migration strategy
        users[username] = {'hash': old_hash, 'needs_migration': True}
    save_users(users)
```

**Effort:** 0.5 days
**Impact:** Critical - Prevents rainbow table attacks

---

#### Priority 2: Add Rate Limiting
```python
# src/security/rate_limiter.py
from datetime import datetime, timedelta
from collections import defaultdict

class RateLimiter:
    def __init__(self, cache_manager):
        self.cache = cache_manager

    def check_rate_limit(
        self,
        user_id: str,
        action: str,
        max_requests: int = 10,
        window_seconds: int = 60
    ) -> bool:
        """
        Check if user exceeded rate limit

        Limits:
        - Chat messages: 20/min per user
        - Web searches: 30/min per user
        - File uploads: 10/min per user
        """
        key = f"rate_limit:{user_id}:{action}"

        # Get current count
        current = self.cache.redis.get(key)
        if current is None:
            # First request in window
            self.cache.redis.setex(key, window_seconds, 1)
            return True

        if int(current) >= max_requests:
            return False

        # Increment counter
        self.cache.redis.incr(key)
        return True

# Integration in call_agent.py
def create_chat_completion(self, user_message: str):
    if not rate_limiter.check_rate_limit(user_id, 'chat_message', max_requests=20):
        st.error("Too many requests. Please wait a moment.")
        return
    # ... rest of implementation
```

**Effort:** 1 day
**Impact:** High - Prevents abuse and API cost overruns

---

#### Priority 3: Input Sanitization
```python
# src/security/input_validator.py
import re
from typing import Optional

class InputValidator:
    @staticmethod
    def sanitize_user_message(message: str, max_length: int = 10000) -> str:
        """Sanitize user input"""
        # Remove null bytes
        message = message.replace('\x00', '')

        # Limit length
        if len(message) > max_length:
            message = message[:max_length]

        # Remove potentially dangerous patterns
        dangerous_patterns = [
            r'<script[^>]*>.*?</script>',  # XSS
            r'javascript:',                 # JS injection
            r'on\w+\s*=',                  # Event handlers
        ]

        for pattern in dangerous_patterns:
            message = re.sub(pattern, '', message, flags=re.IGNORECASE | re.DOTALL)

        return message.strip()

    @staticmethod
    def validate_file_upload(filename: str, file_size: int) -> Optional[str]:
        """Validate uploaded file"""
        # Check extension
        allowed_extensions = {'.py', '.txt', '.md', '.json', '.yaml', '.yml', '.csv'}
        ext = Path(filename).suffix.lower()

        if ext not in allowed_extensions:
            return f"File type '{ext}' not allowed"

        # Check size (max 10MB)
        if file_size > 10 * 1024 * 1024:
            return "File too large (max 10MB)"

        # Check filename for path traversal
        if '..' in filename or '/' in filename or '\\' in filename:
            return "Invalid filename"

        return None  # Valid
```

**Integration:** Add to `src/frontend/app_autogen_enhanced.py:145-156`

**Effort:** 1 day
**Impact:** High - Prevents injection attacks

---

#### Priority 4: Secret Management
**Replace environment files with secret management:**

```python
# configs/secret_manager.py
import os
from typing import Optional

class SecretManager:
    """Centralized secret management"""

    def __init__(self, use_vault: bool = False):
        self.use_vault = use_vault
        if use_vault:
            self._init_vault_client()

    def get_secret(self, key: str) -> Optional[str]:
        """Get secret from vault or environment"""
        if self.use_vault:
            return self._get_from_vault(key)
        return os.getenv(key)

    def _init_vault_client(self):
        """Initialize HashiCorp Vault or AWS Secrets Manager"""
        # For production deployments
        pass

    def _get_from_vault(self, key: str) -> Optional[str]:
        """Retrieve from external vault"""
        # Implementation depends on vault provider
        pass

# Usage in oai_config.py
secret_manager = SecretManager(use_vault=os.getenv('USE_VAULT', 'false') == 'true')
OPENAI_API_KEY = secret_manager.get_secret('OPENAI_API_KEY')
```

**Effort:** 2 days (with vault setup)
**Impact:** Critical for production security

---

## 5. Monitoring & Observability

### Current State
- No logging framework
- No performance metrics
- No error tracking
- No usage analytics

### Recommended Changes

#### Priority 1: Structured Logging
```python
# src/utils/logger.py
import logging
import json
from datetime import datetime

class StructuredLogger:
    def __init__(self, name: str):
        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.INFO)

        # JSON formatter for structured logs
        handler = logging.StreamHandler()
        handler.setFormatter(self._get_formatter())
        self.logger.addHandler(handler)

    def _get_formatter(self):
        class JSONFormatter(logging.Formatter):
            def format(self, record):
                log_data = {
                    'timestamp': datetime.utcnow().isoformat(),
                    'level': record.levelname,
                    'logger': record.name,
                    'message': record.getMessage(),
                    'module': record.module,
                    'function': record.funcName,
                    'line': record.lineno
                }

                if record.exc_info:
                    log_data['exception'] = self.formatException(record.exc_info)

                return json.dumps(log_data)

        return JSONFormatter()

    def log_agent_interaction(
        self,
        agent_name: str,
        action: str,
        user_id: str,
        chat_id: str,
        metadata: dict = None
    ):
        """Log agent interactions for debugging"""
        self.logger.info(
            'Agent interaction',
            extra={
                'agent_name': agent_name,
                'action': action,
                'user_id': user_id,
                'chat_id': chat_id,
                'metadata': metadata or {}
            }
        )

# Usage in agent_scheduler.py
logger = StructuredLogger('agent_scheduler')
logger.log_agent_interaction(
    agent_name='Scheduler',
    action='tool_execution',
    user_id=user_id,
    chat_id=chat_id,
    metadata={'tool': 'web_search', 'query': query}
)
```

**Effort:** 2 days
**Impact:** High - Essential for debugging production issues

---

#### Priority 2: Performance Metrics
```python
# src/monitoring/metrics.py
from prometheus_client import Counter, Histogram, Gauge
import time
from functools import wraps

# Define metrics
agent_requests_total = Counter(
    'agent_requests_total',
    'Total agent requests',
    ['agent_name', 'user_id', 'status']
)

agent_request_duration = Histogram(
    'agent_request_duration_seconds',
    'Agent request duration',
    ['agent_name', 'tool_name']
)

active_chats = Gauge(
    'active_chats',
    'Number of active chat sessions'
)

def track_agent_performance(agent_name: str):
    """Decorator to track agent performance"""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()
            status = 'success'

            try:
                result = await func(*args, **kwargs)
                return result
            except Exception as e:
                status = 'error'
                raise
            finally:
                duration = time.time() - start_time
                agent_request_duration.labels(
                    agent_name=agent_name,
                    tool_name=kwargs.get('tool_name', 'unknown')
                ).observe(duration)

                agent_requests_total.labels(
                    agent_name=agent_name,
                    user_id=kwargs.get('user_id', 'unknown'),
                    status=status
                ).inc()

        return wrapper
    return decorator

# Usage
@track_agent_performance('scheduler')
async def solve_task_with_repo(self, task: str, user_id: str):
    # ... implementation
```

**Effort:** 1 day
**Impact:** Medium - Enables performance optimization

---

#### Priority 3: Error Tracking (Sentry Integration)
```python
# src/monitoring/error_tracker.py
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

def initialize_sentry():
    """Initialize Sentry for error tracking"""
    sentry_sdk.init(
        dsn=os.getenv('SENTRY_DSN'),
        environment=os.getenv('ENVIRONMENT', 'development'),
        traces_sample_rate=0.1,  # 10% of transactions
        integrations=[
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)
        ]
    )

def track_agent_error(
    error: Exception,
    agent_name: str,
    user_id: str,
    chat_id: str,
    context: dict = None
):
    """Track agent-specific errors"""
    with sentry_sdk.push_scope() as scope:
        scope.set_tag('agent_name', agent_name)
        scope.set_user({'id': user_id})
        scope.set_context('chat', {'chat_id': chat_id})

        if context:
            scope.set_context('agent_context', context)

        sentry_sdk.capture_exception(error)
```

**Effort:** 0.5 days
**Impact:** High - Proactive error detection

---

## 6. Code Quality & Architecture

### Recommended Changes

#### Priority 1: Dependency Injection
**Problem:** Hard-coded dependencies throughout codebase

**Solution:**
```python
# src/core/dependency_container.py
from dataclasses import dataclass

@dataclass
class DependencyContainer:
    """Central dependency injection container"""
    storage: 'StorageAdapter'
    cache: 'CacheManager'
    logger: 'StructuredLogger'
    rate_limiter: 'RateLimiter'
    secret_manager: 'SecretManager'

    @classmethod
    def create_production(cls):
        """Create production dependencies"""
        from src.storage.database import ChatDatabase
        from src.storage.cache_manager import CacheManager
        from src.utils.logger import StructuredLogger
        from src.security.rate_limiter import RateLimiter
        from configs.secret_manager import SecretManager

        cache = CacheManager()

        return cls(
            storage=ChatDatabase(),
            cache=cache,
            logger=StructuredLogger('repomaster'),
            rate_limiter=RateLimiter(cache),
            secret_manager=SecretManager(use_vault=True)
        )

    @classmethod
    def create_testing(cls):
        """Create test dependencies (in-memory)"""
        # Use mocks for testing
        pass

# Usage in launcher.py
container = DependencyContainer.create_production()
agent_caller = AgentCaller(dependencies=container)
```

**Effort:** 3 days
**Impact:** High - Improves testability and flexibility

---

#### Priority 2: Unit Testing
**Current coverage:** 0%

**Target:** 70% coverage for core modules

```python
# tests/test_agent_scheduler.py
import pytest
from unittest.mock import Mock, AsyncMock
from src.core.agent_scheduler import RepoMasterAgent

@pytest.fixture
def mock_dependencies():
    return {
        'storage': Mock(),
        'cache': Mock(),
        'logger': Mock()
    }

@pytest.mark.asyncio
async def test_scheduler_web_search_fallback(mock_dependencies):
    """Test scheduler falls back to web search when repo search fails"""
    agent = RepoMasterAgent(dependencies=mock_dependencies)

    # Mock repository search to fail
    agent.run_repository_agent = AsyncMock(return_value=None)

    # Mock web search to succeed
    agent.deep_search_agent.deep_search = AsyncMock(
        return_value="GPU prices: RTX 4090 $1599"
    )

    result = await agent.solve_task_with_repo("What are GPU prices?")

    assert "GPU prices" in result
    agent.deep_search_agent.deep_search.assert_called_once()

# Run with: pytest tests/ --cov=src --cov-report=html
```

**Effort:** 1 week
**Impact:** Critical - Prevents regressions

---

#### Priority 3: API Documentation
```python
# Generate OpenAPI spec for future REST API
# docs/api_spec.yaml
openapi: 3.0.0
info:
  title: RepoMaster API
  version: 1.0.0
paths:
  /chats:
    post:
      summary: Create new chat
      requestBody:
        content:
          application/json:
            schema:
              type: object
              properties:
                user_id:
                  type: string
                agent_mode:
                  type: string
                  enum: [unified, deepsearch, repository_agent, general_assistant]
      responses:
        '201':
          description: Chat created
          content:
            application/json:
              schema:
                type: object
                properties:
                  chat_id:
                    type: string

  /chats/{chat_id}/messages:
    post:
      summary: Send message to agent
      parameters:
        - name: chat_id
          in: path
          required: true
          schema:
            type: string
      requestBody:
        content:
          application/json:
            schema:
              type: object
              properties:
                content:
                  type: string
                  maxLength: 10000
      responses:
        '200':
          description: Agent response
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Message'

components:
  schemas:
    Message:
      type: object
      properties:
        message_id:
          type: integer
        role:
          type: string
          enum: [user, assistant]
        content:
          type: string
        timestamp:
          type: string
          format: date-time
```

**Effort:** 2 days
**Impact:** Medium - Enables API-first development

---

## 7. Deployment & DevOps

### Recommended Changes

#### Priority 1: Containerization
```dockerfile
# Dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    git \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create non-root user
RUN useradd -m -u 1000 repomaster && \
    chown -R repomaster:repomaster /app
USER repomaster

# Expose Streamlit port
EXPOSE 8501

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8501/_stcore/health || exit 1

# Run application
CMD ["streamlit", "run", "launcher.py", "--server.port=8501", "--server.address=0.0.0.0"]
```

```yaml
# docker-compose.yml
version: '3.8'

services:
  app:
    build: .
    ports:
      - "8501:8501"
    environment:
      - DATABASE_URL=postgresql://user:pass@db:5432/repomaster
      - REDIS_URL=redis://redis:6379/0
      - ENVIRONMENT=production
    env_file:
      - .env.production
    depends_on:
      - db
      - redis
    volumes:
      - ./data:/app/data
    restart: unless-stopped

  db:
    image: postgres:15-alpine
    environment:
      - POSTGRES_DB=repomaster
      - POSTGRES_USER=user
      - POSTGRES_PASSWORD=secure_password
    volumes:
      - postgres_data:/var/lib/postgresql/data
    restart: unless-stopped

  redis:
    image: redis:7-alpine
    volumes:
      - redis_data:/data
    restart: unless-stopped

  prometheus:
    image: prom/prometheus:latest
    volumes:
      - ./monitoring/prometheus.yml:/etc/prometheus/prometheus.yml
      - prometheus_data:/prometheus
    ports:
      - "9090:9090"
    restart: unless-stopped

volumes:
  postgres_data:
  redis_data:
  prometheus_data:
```

**Effort:** 1 day
**Impact:** High - Simplifies deployment

---

#### Priority 2: CI/CD Pipeline
```yaml
# .github/workflows/ci.yml
name: CI/CD Pipeline

on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3

      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.11'

      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          pip install pytest pytest-cov pytest-asyncio

      - name: Run tests
        run: pytest tests/ --cov=src --cov-report=xml

      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          file: ./coverage.xml

  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3

      - name: Run linters
        run: |
          pip install ruff black mypy
          ruff check src/
          black --check src/
          mypy src/ --ignore-missing-imports

  build:
    needs: [test, lint]
    runs-on: ubuntu-latest
    if: github.ref == 'refs/heads/main'
    steps:
      - uses: actions/checkout@v3

      - name: Build and push Docker image
        uses: docker/build-push-action@v4
        with:
          context: .
          push: true
          tags: |
            ghcr.io/yourusername/repomaster:latest
            ghcr.io/yourusername/repomaster:${{ github.sha }}
```

**Effort:** 1 day
**Impact:** High - Automated quality checks

---

## 8. Cost Optimization

### Recommended Changes

#### Priority 1: LLM Call Optimization
```python
# src/services/llm_optimizer.py
from typing import Dict, Optional

class LLMCostOptimizer:
    """Optimize LLM usage to reduce costs"""

    # Model cost per 1K tokens (input/output)
    MODEL_COSTS = {
        'gpt-4': (0.03, 0.06),
        'gpt-4-turbo': (0.01, 0.03),
        'gpt-3.5-turbo': (0.0005, 0.0015),
        'claude-3-opus': (0.015, 0.075),
        'claude-3-sonnet': (0.003, 0.015),
        'claude-3-haiku': (0.00025, 0.00125)
    }

    def select_optimal_model(self, task_complexity: str) -> str:
        """
        Select cheapest model that can handle task

        Complexity levels:
        - simple: Summarization, basic Q&A → haiku/gpt-3.5
        - medium: Code generation, analysis → sonnet/gpt-4-turbo
        - complex: Multi-step reasoning, architecture → opus/gpt-4
        """
        model_map = {
            'simple': 'claude-3-haiku',      # $0.25 per 1M input tokens
            'medium': 'gpt-4-turbo',         # $10 per 1M input tokens
            'complex': 'claude-3-opus'       # $15 per 1M input tokens
        }
        return model_map.get(task_complexity, 'claude-3-sonnet')

    def estimate_cost(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int
    ) -> float:
        """Estimate cost for LLM call"""
        if model not in self.MODEL_COSTS:
            return 0.0

        input_cost, output_cost = self.MODEL_COSTS[model]
        return (input_tokens / 1000 * input_cost) + (output_tokens / 1000 * output_cost)

    def should_use_cache(self, query: str, cache_hit_cost: float = 0.001) -> bool:
        """Decide if caching is cost-effective"""
        # If query is likely to be repeated and cache cost < LLM call cost
        estimated_llm_cost = self.estimate_cost('gpt-4-turbo', 500, 200)
        return cache_hit_cost < estimated_llm_cost * 0.5

# Integration in agent_scheduler.py
optimizer = LLMCostOptimizer()

def create_agent_with_optimal_model(task: str):
    complexity = analyze_task_complexity(task)
    model = optimizer.select_optimal_model(complexity)

    return ExtendedAssistantAgent(
        name="scheduler",
        llm_config={"model": model, ...}
    )
```

**Effort:** 2 days
**Impact:** High - Can reduce LLM costs by 60-80%

---

#### Priority 2: Request Batching
```python
# Batch similar requests to reduce API calls
class RequestBatcher:
    def __init__(self, batch_size: int = 5, timeout: float = 1.0):
        self.batch_size = batch_size
        self.timeout = timeout
        self.pending_requests = []

    async def batch_search_queries(self, queries: List[str]) -> List[Dict]:
        """Batch multiple search queries into single API call"""
        # Combine queries intelligently
        combined_query = " OR ".join(f'"{q}"' for q in queries[:self.batch_size])

        # Single API call instead of N calls
        results = await search_engine.search(combined_query)

        # Distribute results back to individual queries
        return self._distribute_results(results, queries)
```

**Effort:** 1 day
**Impact:** Medium - 30-50% reduction in API calls

---

## Implementation Roadmap

### Phase 1: Foundation (Weeks 1-2)
**Priority: Critical**
- [ ] Migrate to SQLite database
- [ ] Implement bcrypt password hashing
- [ ] Add structured logging
- [ ] Set up Docker containerization

### Phase 2: Performance (Weeks 3-4)
**Priority: High**
- [ ] Add Redis caching layer
- [ ] Implement message pagination
- [ ] Add agent result caching
- [ ] Parallel tool execution

### Phase 3: Security (Weeks 5-6)
**Priority: High**
- [ ] Implement rate limiting
- [ ] Add input sanitization
- [ ] Secret management system
- [ ] Sentry error tracking

### Phase 4: Optimization (Weeks 7-8)
**Priority: Medium**
- [ ] LLM cost optimization
- [ ] Smart context window management
- [ ] Async file operations
- [ ] Request batching

### Phase 5: Quality (Weeks 9-10)
**Priority: Medium**
- [ ] Unit test coverage (70%)
- [ ] Dependency injection refactor
- [ ] CI/CD pipeline setup
- [ ] API documentation

### Phase 6: Production (Weeks 11-12)
**Priority: Low**
- [ ] PostgreSQL migration
- [ ] Prometheus monitoring
- [ ] Load testing
- [ ] Production deployment guide

---

## Success Metrics

### Performance
- **Target:** 50% reduction in response time
- **Measure:** P95 latency < 2 seconds for simple queries

### Scalability
- **Target:** Support 100 concurrent users
- **Measure:** <5% error rate under load

### Cost
- **Target:** 70% reduction in LLM API costs
- **Measure:** Cost per conversation < $0.10

### Reliability
- **Target:** 99.5% uptime
- **Measure:** <4 hours downtime per month

### Security
- **Target:** Zero critical vulnerabilities
- **Measure:** Regular security audits, penetration testing

---

## Maintenance Plan

### Daily
- Monitor error rates via Sentry
- Check API cost dashboard
- Review performance metrics

### Weekly
- Database backup verification
- Security patch updates
- Cost optimization review

### Monthly
- Full system audit
- User feedback analysis
- Dependency updates

### Quarterly
- Load testing
- Security penetration testing
- Architecture review

---

## Conclusion

This optimization plan provides a comprehensive roadmap for transforming RepoMaster from a prototype into a production-ready multi-agent system. The phased approach ensures incremental improvements while maintaining system stability.

**Key Focus Areas:**
1. **Database migration** (SQLite → PostgreSQL) for scalability
2. **Security hardening** (bcrypt, rate limiting, input validation)
3. **Performance optimization** (caching, pagination, async I/O)
4. **Cost reduction** (smart model selection, request batching)
5. **Monitoring** (structured logging, metrics, error tracking)

**Estimated Total Effort:** 12 weeks (1 full-time developer)

**Expected ROI:**
- 70% cost reduction in LLM usage
- 50% faster response times
- 10x user scalability
- Production-grade security and reliability

---

**Document Version:** 1.0
**Last Updated:** 2025-12-06
**Next Review:** 2025-12-20

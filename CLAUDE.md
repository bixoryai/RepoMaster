# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Quick Start

### Installation & Configuration
```bash
pip install -r requirements.txt
cp configs/env.example configs/.env
# Edit configs/.env with your API keys (SERPER_API_KEY, JINA_API_KEY required)
```

### Launch Commands

**Windows (One-Click Launch):**
```cmd
# Double-click launch_repomaster.bat in the project root
# OR run from command line:
launch_repomaster.bat
```

**Manual Launch (All Platforms):**
```bash
# Windows - MUST use -X utf8 flag for proper character encoding
python -X utf8 launcher.py --mode frontend --streamlit-port 7188

# Linux/Mac
python launcher.py --mode frontend --streamlit-port 7188

# CLI - Unified Multi-Agent Interface (recommended for terminal use)
python -X utf8 launcher.py --mode backend --backend-mode unified  # Windows
python launcher.py --mode backend --backend-mode unified          # Linux/Mac

# Direct Agent Access (for testing/development)
python -X utf8 launcher.py --mode backend --backend-mode deepsearch        # Deep Search Agent
python -X utf8 launcher.py --mode backend --backend-mode general_assistant # Programming Assistant
python -X utf8 launcher.py --mode backend --backend-mode repository_agent  # Repository Agent
```

**Access the Web Interface:**
- URL: `http://localhost:7188`
- Default port: 7188 (configurable with `--streamlit-port`)

### Windows Compatibility Notes

**IMPORTANT for Windows users:**
1. **Always use `-X utf8` flag** when running Python commands to avoid Unicode encoding errors
2. **Use the provided `launch_repomaster.bat`** script for easiest startup
3. All emoji characters have been replaced with plain text for console compatibility
4. If you see encoding errors, ensure you're using the UTF-8 flag

### Running Tests
```bash
python test_config.py                                    # Configuration validation
pytest tests/                                            # Full test suite
python -m core.git_task --config configs/gittaskbench.yaml  # Benchmark tasks
```

## Multi-Agent System Architecture

RepoMaster implements a **hierarchical multi-agent system** with three specialized agents that work independently or collaboratively.

### Agent Hierarchy

**1. RepoMasterAgent (Scheduler)** - `src/core/agent_scheduler.py`
- Central orchestrator that routes tasks to appropriate execution modes
- Supports 4 modes: Web Search, Repository (GitHub/Local), General Code Assistant, and Unified
- Entry points:
  - `solve_task_with_repo(task)` - Main API, automatically selects mode
  - `run_repository_agent(task, repository, input_data)` - GitHub/local repos with task execution
  - `run_general_code_assistant(task, work_directory)` - General programming without specific repo
  - `web_search(query)` - Delegates to DeepSearchAgent

**2. Deep Search Agent** - `src/services/agents/deep_search_agent.py`
- Two-agent system: `researcher` (thinking/analysis) + `executor` (tool execution)
- Uses SerperAPI for web search + Jina for content extraction
- Implements **dynamic message summarization** to manage token limits (summarizes tool responses > 2000 tokens)
- Tools: web searching, URL browsing, optional code generation

**3. Code Explorer Agent** - `src/core/agent_code_explore.py`
- Two-agent system: `Code_Explorer` (analysis) + `Coder_Excuter` (code execution)
- Uses CodeExplorerTools for repository understanding
- Implements **token-aware conversation restart** mechanism
- Execution modes: Docker (via EnhancedDockerCommandLineCodeExecutor) or local venv

### Interaction Flow

**Repository Task Flow:**
```
User Task → RepoMasterAgent.solve_task_with_repo()
  ↓
  Scheduler analyzes task → determines mode
  ↓
  [Repository Mode Path]
  1. github_repo_search() → Deep Search finds repos
  2. run_repository_agent() → TaskManager.initialize_tasks()
  3. AgentRunner.run_agent() → creates CodeExplorer
  4. CodeExplorer.a_code_analysis()
     - Code_Explorer (plans) ↔ Coder_Excuter (executes)
     - Uses CodeExplorerTools for repository understanding
     - Can call issue_solution_search() if stuck
  5. Returns result → summarized by scheduler
```

**General Programming Flow:**
```
User Task → run_general_code_assistant()
  ↓
  Creates CodeExplorer without repo_path
  ↓
  Code_Explorer ↔ Coder_Excuter dialog
  ↓
  Returns execution results
```

**Deep Search Flow:**
```
User Query → AutogenDeepSearchAgent.deep_search()
  ↓
  Researcher plans → Executor performs tools
  ↓
  Dynamic summarization if tool responses > 2000 tokens
  ↓
  Returns research report
```

## Core Components

### Repository Understanding System

**GlobalCodeTreeBuilder** - `src/core/tree_code.py`
- Parses entire repository using AST and tree-sitter
- Builds structured representations: modules, classes, functions, other_files
- Creates call graphs and dependency relationships using NetworkX
- Performance limits: 3-level depth, 40 files per directory
- Generates importance scores via ImportanceAnalyzer

**ImportanceAnalyzer** - `src/core/importance_analyzer.py`
- Multi-dimensional scoring: usage frequency (2.0x), module references (3.0x), git history (4.0x), complexity (1.0x)
- Semantic keywords: 'main', 'core', 'api', 'service', 'manager', etc.
- Builds module dependency graphs for relationship analysis

**CodeExplorerTools** - `src/core/tool_code_explorer.py`
- Exposes repository as LLM-callable tools:
  - `list_repository_structure` - Get overview with importance scores
  - `search_keyword_include_code` - Search with context
  - `view_class_details` / `view_function_details` - Inspect code
  - `find_references` / `find_dependencies` - Trace relationships
  - `view_file_content` - Read files
  - Edit file operations
- Implements smart caching and token-aware truncation

### Task Management & Execution

**TaskManager & AgentRunner** - `src/core/git_task.py`
- PathManager: Creates unique workspaces (`coding/{timestamp}_{random}`) for isolation
- DataProcessor: Handles dataset copying, linking, repository cloning
- Prepares task prompts with placeholders: `{repo_path}`, `{input_data}`, `{output_dir_path}`
- Supports both GitHub cloning and local repository copying

**Code Execution Infrastructure:**
- **Docker Mode**: `src/core/agent_docker_executor.py` - EnhancedDockerCommandLineCodeExecutor
  - Extends AutoGen's DockerCommandLineCodeExecutor
  - `keep_same_path` mode for consistent host/container paths
  - Network modes: host (default), bridge, none
- **Virtual Environment Mode** (default): LocalCommandLineCodeExecutor with venv_context
  - Persistent venv: `.venvs/persistent_venv`
  - 2-hour timeout for long-running tasks

### Conversation Management

**ConversationManager** - `src/core/conversation_manager.py`
- Maintains CLI session context with message history
- Implements **dialogue optimization** to compress history
- Modes: persistent (saves to disk) or ephemoral
- Used by all backend CLI modes

### AutoGen Extensions

**ExtendedAssistantAgent & ExtendedUserProxyAgent** - `src/services/autogen_upgrade/base_agent.py`
- Detects conflicts between code blocks and tool calls (prefers code execution)
- File monitoring, pip error handling, execution result filtering
- `history_message_load` for conversation continuity
- Filters duplicate shell commands and failed sessions

## Key Architectural Patterns

### 1. Dynamic Context Management
- Token-aware conversation summarization in Deep Search and Code Explorer
- Hierarchical message history optimization
- Context limits trigger conversation restart with summary

### 2. Tool Registration Pattern
- `register_toolkits()` function wraps Python functions as AutoGen tools
- Automatic schema generation from type hints
- Shared between scheduler ↔ executor pairs

### 3. Lazy Agent Initialization
- Deep Search Agent created on-demand in AgentToolLibrary
- Avoids circular imports, reduces startup overhead

### 4. Multi-Level Fallback
- Repository mode → tries multiple repos sequentially
- If all repos fail → fallback to general code assistant
- Conversation token limit → restart with summary

### 5. Execution Safety
- Output filtering: removes pip installation noise
- Token-aware result truncation
- Failed execution session removal from history
- File monitoring to track created outputs

## Configuration System

### Environment Configuration - `configs/.env`
Required keys:
- `SERPER_API_KEY` - Google search (get at https://serper.dev/login)
- `JINA_API_KEY` - Web content extraction (get at https://jina.ai/)
- At least one LLM provider: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, or `GEMINI_API_KEY`

### API Configuration - `configs/oai_config.py`
- Supports multiple providers: OpenAI, Claude, DeepSeek, Azure, Gemini
- Service-specific configs: `deepsearch`, `code_explore`
- Fallback chain for reliability
- Use `validate_and_get_fallback_config()` to get active config

### Mode Configuration - `configs/mode_config.py`
- Frontend: Streamlit web interface settings (port, host, upload limits)
- Backend modes: unified, deepsearch, general_assistant, repository_agent
- Execution config: work directory, timeout, Docker settings

## Important File Locations

### Core Agent System
- `src/core/agent_scheduler.py` - RepoMasterAgent (main entry point)
- `src/core/agent_code_explore.py` - Code Explorer Agent
- `src/services/agents/deep_search_agent.py` - Deep Search Agent
- `src/services/agents/agent_general_coder.py` - General Coder Agent

### Repository Analysis
- `src/core/tree_code.py` - GlobalCodeTreeBuilder
- `src/core/importance_analyzer.py` - ImportanceAnalyzer
- `src/core/tool_code_explorer.py` - CodeExplorerTools

### Task Management
- `src/core/git_task.py` - TaskManager, AgentRunner
- `src/core/agent_docker_executor.py` - Docker execution

### Frontend
- `src/frontend/app_autogen_enhanced.py` - Streamlit web interface
- `src/frontend/terminal_show.py` - CLI display utilities

### Services
- `src/services/agents/agent_tool_library.py` - Composable tool provider
- `src/services/autogen_upgrade/` - AutoGen extensions

## Development Notes

### When Adding New Tools
1. Add function to appropriate module (e.g., `tool_code_explorer.py`)
2. Use type hints for automatic schema generation
3. Register via `register_toolkits()` in agent initialization
4. Update tool descriptions to be LLM-friendly

### When Modifying Agents
- Be aware of token limits and summarization triggers
- Test both Docker and venv execution modes
- Ensure tool calls don't conflict with code execution
- Check conversation history handling for context windows

### When Working with Repository Analysis
- GlobalCodeTreeBuilder has performance limits (depth=3, max_files_per_dir=40)
- ImportanceAnalyzer scores are cached per repository
- CodeExplorerTools implement smart truncation for large codebases

### Debugging Tips
- Set `--log-level DEBUG` to see detailed AutoGen interactions
- Check `coding/` directory for execution workspaces
- Failed sessions are filtered from chat history
- Use `--skip-config-check` to bypass API validation during testing

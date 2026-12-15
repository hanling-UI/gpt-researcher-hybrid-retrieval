import asyncio
import json
import os
import re
import time
import shutil
import traceback
from typing import Awaitable, Dict, List, Any
from fastapi.responses import JSONResponse, FileResponse
from gpt_researcher.document.document import DocumentLoader
from gpt_researcher import GPTResearcher
from gpt_researcher.actions import stream_output
# This module is imported under two different package names: as
# `backend.server.server_utils` (main.py / the Procfile entrypoint) and as
# `server.server_utils` (backend/server/app.py prepends backend/ to sys.path).
# Only the first can resolve `backend.utils`, so fall back to the bare name.
try:
    from backend.utils import write_md_to_pdf, write_md_to_word, write_text_to_md
except ImportError:  # pragma: no cover - legacy sys.path-shimmed import
    from utils import write_md_to_pdf, write_md_to_word, write_text_to_md
from pathlib import Path
from datetime import datetime

# 访问控制模块也要兼容两种导入路径（backend.server.* 与 server.*）
try:
    from backend.server import access
except ImportError:  # pragma: no cover - legacy sys.path-shimmed import
    from server import access
from fastapi import HTTPException, WebSocketDisconnect
import logging
import hashlib

from .multi_agent_runner import run_multi_agent_task

# Import chat agent
try:
    import sys
    backend_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if backend_path not in sys.path:
        sys.path.insert(0, backend_path)
    from chat.chat import ChatAgentWithMemory
except ImportError:
    ChatAgentWithMemory = None

logger = logging.getLogger(__name__)

class CustomLogsHandler:
    """Custom handler to capture streaming logs from the research process"""
    def __init__(self, websocket, task: str):
        self.logs = []
        self.websocket = websocket
        sanitized_filename = sanitize_filename(f"task_{int(time.time())}_{task}")
        self.log_file = os.path.join("outputs", f"{sanitized_filename}.json")
        self.timestamp = datetime.now().isoformat()
        # Initialize log file with metadata
        os.makedirs("outputs", exist_ok=True)
        with open(self.log_file, 'w') as f:
            json.dump({
                "timestamp": self.timestamp,
                "events": [],
                "content": {
                    "query": "",
                    "sources": [],
                    "context": [],
                    "report": "",
                    "costs": 0.0
                }
            }, f, indent=2)

    async def send_json(self, data: Dict[str, Any]) -> None:
        """Store log data and send to websocket"""
        # Send to websocket for real-time display
        if self.websocket:
            await self.websocket.send_json(data)
            
        # Read current log file
        with open(self.log_file, 'r') as f:
            log_data = json.load(f)
            
        # Update appropriate section based on data type
        if data.get('type') == 'logs':
            log_data['events'].append({
                "timestamp": datetime.now().isoformat(),
                "type": "event",
                "data": data
            })
        else:
            # Update content section for other types of data
            log_data['content'].update(data)
            
        # Save updated log file
        with open(self.log_file, 'w') as f:
            json.dump(log_data, f, indent=2)


class Researcher:
    def __init__(self, query: str, report_type: str = "research_report"):
        self.query = query
        self.report_type = report_type
        # Generate unique ID for this research task
        self.research_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{hash(query)}"
        # Initialize logs handler with research ID
        self.logs_handler = CustomLogsHandler(None, self.research_id)
        self.researcher = GPTResearcher(
            query=query,
            report_type=report_type,
            websocket=self.logs_handler
        )

    async def research(self) -> dict:
        """Conduct research and return paths to generated files"""
        await self.researcher.conduct_research()
        report = await self.researcher.write_report()
        
        # Generate the files
        sanitized_filename = sanitize_filename(f"task_{int(time.time())}_{self.query}")
        file_paths = await generate_report_files(report, sanitized_filename)
        
        # Get the JSON log path that was created by CustomLogsHandler
        json_relative_path = _to_web_path(os.path.relpath(self.logs_handler.log_file).replace("\\", "/"))
        
        return {
            "output": {
                **file_paths,  # Include PDF, DOCX, and MD paths
                "json": json_relative_path
            }
        }

def sanitize_filename(filename: str) -> str:
    # Split into components
    prefix, timestamp, *task_parts = filename.split('_')
    task = '_'.join(task_parts)
    task_hash = hashlib.md5(task.encode('utf-8', errors='ignore')).hexdigest()[:10]
            
    # Reassemble and clean the filename
    sanitized = f"{prefix}_{timestamp}_{task_hash}"
    return re.sub(r"[^\w\s-]", "", sanitized).strip()


async def handle_start_command(websocket, data: str, manager):
    json_data = json.loads(data[6:])

    # 每日研究次数上限：每次研究都会调用付费模型接口，演示站必须封顶。
    # 未配置 ACCESS_PASSWORD 时 access.consume() 直接放行（本地开发不受影响）。
    allowed, remaining = access.consume()
    if not allowed:
        await websocket.send_json({
            "type": "logs",
            "output": access.limit_message(),
            "content": access.limit_message(),
        })
        return

    (
        task,
        report_type,
        source_urls,
        document_urls,
        tone,
        headers,
        report_source,
        query_domains,
        mcp_enabled,
        mcp_strategy,
        mcp_configs,
        max_search_results,
    ) = extract_command_data(json_data)

    if not task or not report_type:
        print("Error: Missing task or report_type")
        return

    # Create logs handler with websocket and task
    logs_handler = CustomLogsHandler(websocket, task)
    # Initialize log content with query
    await logs_handler.send_json({
        "query": task,
        "sources": [],
        "context": [],
        "report": ""
    })

    sanitized_filename = sanitize_filename(f"task_{int(time.time())}_{task}")
    owner = "local"
    if access.gate_enabled():
        owner = websocket.cookies.get(access.OWNER_COOKIE) or "local"

    if report_type == "evidence_brief":
        # 阶段 D：工具驱动的证据简报流程（search/fetch/extract/verify/export）
        try:
            from .evidence_research import run_evidence_brief
        except ImportError:  # 兼容 server.* 导入路径
            from server.evidence_research import run_evidence_brief
        report, evidence_payload = await run_evidence_brief(
            task, websocket, headers or {}, sanitized_filename, owner)
        report = str(report)
        try:
            await websocket.send_json({"type": "report", "output": report})
        except Exception as exc:  # noqa: BLE001
            logger.warning("发送工具模式报告失败：%s", exc)
        evidence_payload["type"] = "evidence"
        try:
            await websocket.send_json(evidence_payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("发送工具模式证据事件失败：%s", exc)
    else:
        report = await manager.start_streaming(
            task,
            report_type,
            report_source,
            source_urls,
            document_urls,
            tone,
            websocket,
            headers,
            query_domains,
            mcp_enabled,
            mcp_strategy,
            mcp_configs,
            max_search_results,
            return_researcher=True,
        )
        gptr = None
        if isinstance(report, tuple):
            report, gptr = report
        report = str(report)

        # 真实来源落库 + 论断证据校验：页面内嵌证据面板与 /evidence/{id} 都依赖它
        sources = []
        if gptr is not None:
            try:
                sources = list(getattr(gptr, "research_sources", []) or [])
            except Exception:  # noqa: BLE001
                sources = []
        try:
            try:
                from .research_evidence import persist_research_evidence, save_report_record
                from .stores import report_store
            except ImportError:  # 兼容 server.* 导入路径
                from server.research_evidence import persist_research_evidence, save_report_record
                from server.stores import report_store
            try:
                evidence_payload = persist_research_evidence(
                    sanitized_filename, task, report, sources, owner=owner)
                await save_report_record(report_store, sanitized_filename, owner, task, report, sources)
                evidence_payload["type"] = "evidence"
                await websocket.send_json(evidence_payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning("证据落库/发送失败（研究结果仍可查看）：%s", exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("证据事件准备失败：%s", exc)

    # 报告正文已经流式发完了，立刻通知前端"研究阶段结束"，**不要等文件生成**。
    # 免费实例只有 0.1 CPU，WeasyPrint 渲染一份中文长报告要几分钟；
    # 等它会让页面一直停在"研究进行中"：转圈不停、聊天框不显示、下载条不出来。
    # 前端收到这条会调用 updateState('finished')，聊天和下载条立刻可用，
    # 具体文件链接等后面那条 path 消息到了再填。
    try:
        await websocket.send_json({"type": "report_finished"})
    except Exception as exc:  # 连接已断也不能影响后续文件生成
        logger.warning("发送 report_finished 失败：%s", exc)

    # Markdown 写盘是毫秒级的；PDF / Word 改成"点击时才生成"的按需接口。
    #
    # 为什么不在这里直接生成：免费实例只有 0.1 CPU，WeasyPrint 渲染中文长报告
    # 要几分钟。同步生成会让下载按钮几分钟后才出现（用户干等），
    # 而且不点下载的人白花了这份 CPU。
    stem = sanitized_filename
    file_paths = {
        "md": _to_web_path(await write_text_to_md(report, stem)),
        "json": _to_web_path(os.path.relpath(logs_handler.log_file).replace("\\", "/")),
        "pdf": f"/api/export/{stem}?format=pdf",
        "docx": f"/api/export/{stem}?format=docx",
    }
    await send_file_paths(websocket, file_paths)


async def handle_human_feedback(data: str):
    feedback_data = json.loads(data[14:])  # Remove "human_feedback" prefix
    print(f"Received human feedback: {feedback_data}")
    # TODO: Add logic to forward the feedback to the appropriate agent or update the research state


async def handle_chat_command(websocket, data: str):
    """Handle chat command from WebSocket."""
    try:
        # Parse chat data - format is "chat {json_data}"
        json_str = data[5:].strip()  # Remove "chat " prefix
        chat_data = json.loads(json_str)
        
        message = chat_data.get("message", "")
        report = chat_data.get("report", "")
        messages = chat_data.get("messages", [])
        
        # If only message is provided, convert to messages format
        if message and not messages:
            messages = [{"role": "user", "content": message}]
        
        if not messages:
            await websocket.send_json({
                "type": "chat",
                "content": "No message provided.",
                "role": "assistant"
            })
            return
        
        # Check if ChatAgentWithMemory is available
        if ChatAgentWithMemory is None:
            await websocket.send_json({
                "type": "chat",
                "content": "Chat functionality is not available. Please check the server configuration.",
                "role": "assistant"
            })
            return
        
        # Create chat agent with the report context
        chat_agent = ChatAgentWithMemory(
            report=report,
            config_path="default",
            headers=None
        )
        
        # Process the chat
        response_content, tool_calls_metadata = await chat_agent.chat(messages, websocket)
        
        # Send response back via WebSocket
        await websocket.send_json({
            "type": "chat",
            "content": response_content,
            "role": "assistant",
            "metadata": {
                "tool_calls": tool_calls_metadata
            } if tool_calls_metadata else None
        })
        
        logger.info(f"Chat response sent successfully")
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse chat data: {e}")
        await websocket.send_json({
            "type": "chat",
            "content": f"Error: Invalid message format - {str(e)}",
            "role": "assistant"
        })
    except Exception as e:
        logger.error(f"Error handling chat command: {e}\n{traceback.format_exc()}")
        await websocket.send_json({
            "type": "chat",
            "content": f"Error processing your message: {str(e)}",
            "role": "assistant"
        })

def _to_web_path(path: str) -> str:
    """把后端产出的文件路径转成前端能直接用的站点绝对 URL。

    write_md_to_word 之类返回的是 "outputs/xxx.docx" 这种相对路径。
    浏览器拿到相对路径后会**按当前页面地址**拼接：页面在 "/" 时拼成
    "/outputs/xxx.docx"（正确），页面在 "/report/xxx" 时就会拼成
    "/report/outputs/xxx.docx"（404）。前端任何一次路由变化都会让下载
    按钮失效，属于隐性 bug。

    统一加前导斜杠，让它永远相对站点根目录解析。
    """
    if not path:
        return ""
    if path.startswith(("http://", "https://", "/")):
        return path
    return "/" + path


async def generate_report_files(report: str, filename: str) -> Dict[str, str]:
    """生成三种格式的报告文件，每种独立失败，互不影响。

    PDF 依赖 WeasyPrint 的系统库（libpango 等），在精简镜像里缺失时会抛异常。
    这里逐个 try/except：PDF 挂了不应该让 Word 和 Markdown 也拿不到，
    返回空字符串的那一项，前端会隐藏对应按钮。
    """
    results: Dict[str, str] = {}
    generators = (
        ("pdf", write_md_to_pdf),
        ("docx", write_md_to_word),
        ("md", write_text_to_md),
    )
    # PDF 在免费实例（0.1 CPU）上渲染中文长报告可能要几分钟。
    # 给一个上限：超时只当这一种格式失败，不能让整条链路无限等——
    # 否则前端永远收不到含 pdf 的 path 消息，按钮一直是灰的。
    timeouts = {"pdf": 240, "docx": 120, "md": 30}
    for key, generate in generators:
        try:
            results[key] = _to_web_path(
                await asyncio.wait_for(generate(report, filename), timeout=timeouts[key])
            )
        except asyncio.TimeoutError:
            logger.warning("生成 %s 超时（>%ss），跳过", key, timeouts[key])
            results[key] = ""
        except Exception as exc:  # noqa: BLE001 - 单格式失败不能拖垮整体
            logger.warning("生成 %s 失败，跳过：%s", key, exc)
            results[key] = ""
    return results


async def send_file_paths(websocket, file_paths: Dict[str, str]):
    await websocket.send_json({"type": "path", "output": file_paths})


def get_config_dict(
    langchain_api_key: str, openai_api_key: str, tavily_api_key: str,
    google_api_key: str, google_cx_key: str, bing_api_key: str,
    searchapi_api_key: str, serpapi_api_key: str, serper_api_key: str, searx_url: str
) -> Dict[str, str]:
    return {
        "LANGCHAIN_API_KEY": langchain_api_key or os.getenv("LANGCHAIN_API_KEY", ""),
        "OPENAI_API_KEY": openai_api_key or os.getenv("OPENAI_API_KEY", ""),
        "TAVILY_API_KEY": tavily_api_key or os.getenv("TAVILY_API_KEY", ""),
        "GOOGLE_API_KEY": google_api_key or os.getenv("GOOGLE_API_KEY", ""),
        "GOOGLE_CX_KEY": google_cx_key or os.getenv("GOOGLE_CX_KEY", ""),
        "BING_API_KEY": bing_api_key or os.getenv("BING_API_KEY", ""),
        "SEARCHAPI_API_KEY": searchapi_api_key or os.getenv("SEARCHAPI_API_KEY", ""),
        "SERPAPI_API_KEY": serpapi_api_key or os.getenv("SERPAPI_API_KEY", ""),
        "SERPER_API_KEY": serper_api_key or os.getenv("SERPER_API_KEY", ""),
        "SEARX_URL": searx_url or os.getenv("SEARX_URL", ""),
        "LANGCHAIN_TRACING_V2": os.getenv("LANGCHAIN_TRACING_V2", "true"),
        "DOC_PATH": os.getenv("DOC_PATH", "./my-docs"),
        "RETRIEVER": os.getenv("RETRIEVER", ""),
        "EMBEDDING_MODEL": os.getenv("OPENAI_EMBEDDING_MODEL", "")
    }


def update_environment_variables(config: Dict[str, str]):
    for key, value in config.items():
        os.environ[key] = value


async def handle_file_upload(file, DOC_PATH: str) -> Dict[str, str]:
    file_path = os.path.join(DOC_PATH, os.path.basename(file.filename))
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    print(f"File uploaded to {file_path}")

    document_loader = DocumentLoader(DOC_PATH)
    await document_loader.load()

    return {"filename": file.filename, "path": file_path}


async def handle_file_deletion(filename: str, DOC_PATH: str) -> JSONResponse:
    file_path = os.path.join(DOC_PATH, os.path.basename(filename))
    if os.path.exists(file_path):
        os.remove(file_path)
        print(f"File deleted: {file_path}")
        return JSONResponse(content={"message": "File deleted successfully"})
    else:
        print(f"File not found: {file_path}")
        return JSONResponse(status_code=404, content={"message": "File not found"})


async def execute_multi_agents(manager) -> Any:
    websocket = manager.active_connections[0] if manager.active_connections else None
    if websocket:
        report = await run_multi_agent_task("Is AI in a hype cycle?", websocket, stream_output)
        return {"report": report}
    else:
        return JSONResponse(status_code=400, content={"message": "No active WebSocket connection"})


async def handle_websocket_communication(websocket, manager):
    running_task: asyncio.Task | None = None

    def run_long_running_task(awaitable: Awaitable) -> asyncio.Task:
        async def safe_run():
            try:
                await awaitable
            except asyncio.CancelledError:
                logger.info("Task cancelled.")
                raise
            except Exception as e:
                logger.error(f"Error running task: {e}\n{traceback.format_exc()}")
                await websocket.send_json(
                    {
                        "type": "logs",
                        "content": "error",
                        "output": f"Error: {e}",
                    }
                )

        return asyncio.create_task(safe_run())

    try:
        while True:
            try:
                data = await websocket.receive_text()
                logger.info(f"Received WebSocket message: {data[:50]}..." if len(data) > 50 else data)
                
                if data == "ping":
                    await websocket.send_text("pong")
                elif running_task and not running_task.done():
                    # discard any new request if a task is already running
                    logger.warning(
                        f"Received request while task is already running. Request data preview: {data[: min(20, len(data))]}..."
                    )
                    await websocket.send_json(
                        {
                            "type": "logs",
                            "content": "warning",
                            "output": "Task already running. Please wait.",
                        }
                    )
                # Normalize command detection by checking startswith after stripping whitespace
                elif data.strip().startswith("start"):
                    logger.info(f"Processing start command")
                    running_task = run_long_running_task(
                        handle_start_command(websocket, data, manager)
                    )
                elif data.strip().startswith("human_feedback"):
                    logger.info(f"Processing human_feedback command")
                    running_task = run_long_running_task(handle_human_feedback(data))
                elif data.strip().startswith("chat"):
                    logger.info(f"Processing chat command")
                    running_task = run_long_running_task(handle_chat_command(websocket, data))
                else:
                    error_msg = f"Error: Unknown command or not enough parameters provided. Received: '{data[:100]}...'" if len(data) > 100 else f"Error: Unknown command or not enough parameters provided. Received: '{data}'"
                    logger.error(error_msg)
                    print(error_msg)
                    await websocket.send_json({
                        "type": "error",
                        "content": "error",
                        "output": "Unknown command received by server"
                    })
            except WebSocketDisconnect:
                # A closed tab or a new research run closing the old socket is a
                # normal disconnect, not an error. Let the endpoint clean it up.
                raise
            except Exception as e:
                logger.error(f"WebSocket error: {str(e)}\n{traceback.format_exc()}")
                print(f"WebSocket error: {e}")
                break
    finally:
        if running_task and not running_task.done():
            running_task.cancel()

def extract_command_data(json_data: Dict) -> tuple:
    return (
        json_data.get("task"),
        json_data.get("report_type"),
        json_data.get("source_urls"),
        json_data.get("document_urls"),
        json_data.get("tone"),
        json_data.get("headers", {}),
        json_data.get("report_source"),
        json_data.get("query_domains", []),
        json_data.get("mcp_enabled", False),
        json_data.get("mcp_strategy", "fast"),
        json_data.get("mcp_configs", []),
        json_data.get("max_search_results"),
    )

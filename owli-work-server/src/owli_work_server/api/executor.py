"""HTTP 请求执行器：变量替换、请求发送、变量提取、断言验证。

基于 httpx 异步发送请求，支持：
- {{variable}} 模板变量替换（URL/headers/params/body）
- 变量提取器（status/header/body_json/body_text → 环境变量）
- 断言验证（eq/neq/contains/gt/lt/exists/regex）
- 编排序列顺序执行（提取变量自动传递给后续步骤）
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# {{variable_name}} 匹配模式
_VAR_PATTERN = re.compile(r"\{\{(\w+)\}\}")

# 默认超时 30s
_DEFAULT_TIMEOUT = 30.0


def substitute_variables(text: str, variables: dict[str, str]) -> tuple[str, list[str]]:
    """将 {{variable}} 占位符替换为实际值。

    Returns:
        (替换后的文本, 未找到的变量名列表)
    """
    missing: list[str] = []

    def replacer(m: re.Match) -> str:
        var_name = m.group(1)
        if var_name in variables:
            return variables[var_name]
        missing.append(var_name)
        return m.group(0)

    result = _VAR_PATTERN.sub(replacer, text)
    return result, missing


def _substitute_dict(d: dict[str, str], variables: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """对字典所有 value 执行变量替换。"""
    result: dict[str, str] = {}
    all_missing: list[str] = []
    for k, v in d.items():
        replaced, missing = substitute_variables(v, variables)
        result[k] = replaced
        all_missing.extend(missing)
    return result, all_missing


def _extract_jsonpath(data: Any, path: str) -> str | None:
    """使用 JSONPath 从 JSON 数据中提取值。"""
    try:
        from jsonpath_ng import parse as jp_parse
        matches = [str(m.value) for m in jp_parse(path).find(data)]
        if matches:
            return matches[0]
        return None
    except Exception as e:
        logger.debug(f"JSONPath 提取失败 '{path}': {e}")
        return None


def _run_assertion(
    assertion: dict,
    status_code: int,
    headers: dict[str, str],
    body: str,
    time_ms: float,
) -> dict:
    """执行单个断言，返回结果。"""
    source = assertion.get("source", "status")
    path = assertion.get("path", "")
    operator = assertion.get("operator", "eq")
    expected = assertion.get("expected", "")

    # 提取实际值
    actual = ""
    if source == "status":
        actual = str(status_code)
    elif source == "header":
        # header 名不区分大小写查找
        for hk, hv in headers.items():
            if hk.lower() == path.lower():
                actual = hv
                break
    elif source == "body_json":
        try:
            data = json.loads(body)
            actual = _extract_jsonpath(data, path) or ""
        except Exception:
            actual = ""
    elif source == "body_text":
        actual = body
    elif source == "time":
        actual = str(time_ms)

    # 执行比较
    passed = False
    error_msg = ""
    try:
        if operator == "eq":
            passed = actual == expected
        elif operator == "neq":
            passed = actual != expected
        elif operator == "contains":
            passed = expected in actual
        elif operator == "not_contains":
            passed = expected not in actual
        elif operator == "gt":
            passed = float(actual) > float(expected)
        elif operator == "lt":
            passed = float(actual) < float(expected)
        elif operator == "exists":
            passed = bool(actual)
        elif operator == "regex":
            import re as re_module
            passed = bool(re_module.search(expected, actual))
        else:
            error_msg = f"未知操作符: {operator}"
    except (ValueError, TypeError) as e:
        error_msg = str(e)

    if not passed and not error_msg:
        error_msg = f"期望 {expected}，实际 {actual}"

    return {
        "id": assertion.get("id", ""),
        "passed": passed,
        "source": source,
        "path": path,
        "operator": operator,
        "expected": expected,
        "actual": actual,
        "error": error_msg if not passed else "",
    }


def _run_extractor(
    extractor: dict,
    status_code: int,
    headers: dict[str, str],
    body: str,
) -> str | None:
    """执行变量提取，返回提取到的值。"""
    source = extractor.get("source", "body_json")
    path = extractor.get("path", "")

    if source == "status":
        return str(status_code)
    elif source == "header":
        for hk, hv in headers.items():
            if hk.lower() == path.lower():
                return hv
        return None
    elif source == "body_json":
        try:
            data = json.loads(body)
            return _extract_jsonpath(data, path)
        except Exception:
            return None
    elif source == "body_text":
        return body
    return None


def _evaluate_condition(condition: str, variables: dict[str, str]) -> tuple[bool, str]:
    """评估条件表达式。

    支持格式：
      - "{{var}} == value"
      - "{{var}} != value"
      - "{{var}} contains value"
      - "{{var}} exists"
      - "{{var}} gt 100" / "{{var}} lt 100"
    空字符串视为无条件通过。

    Returns:
        (是否满足, 求值描述)
    """
    condition = condition.strip()
    if not condition:
        return True, "无条件"

    # 先做变量替换
    replaced, missing = substitute_variables(condition, variables)
    if missing:
        return False, f"条件中变量未定义: {missing}"

    # 解析操作符
    operators = ["==", "!=", "contains", "exists", "gt", "lt", ">=", "<=", ">", "<"]
    parts = None
    op_used = None
    for op in operators:
        # 用空格分隔的形式
        import re as re_mod
        m = re_mod.match(r"^(.+?)\s+" + re_mod.escape(op) + r"\s+(.+)$", replaced)
        if m:
            parts = (m.group(1).strip(), op, m.group(2).strip())
            op_used = op
            break

    # 特殊处理 exists（不需要右值）
    if not parts:
        import re as re_mod2
        m = re_mod2.match(r"^(.+?)\s+exists$", replaced, re_mod2.IGNORECASE)
        if m:
            val = m.group(1).strip().strip('"').strip("'")
            passed = bool(val) and val.lower() not in ("null", "none", "")
            return passed, f"{val} exists → {passed}"
        return False, f"无法解析条件: {replaced}"

    left, op, right = parts
    left = left.strip('"').strip("'")
    right = right.strip('"').strip("'")

    try:
        if op in ("==", ):
            passed = left == right
        elif op in ("!=", ):
            passed = left != right
        elif op == "contains":
            passed = right in left
        elif op in ("gt", ">"):
            passed = float(left) > float(right)
        elif op in ("lt", "<"):
            passed = float(left) < float(right)
        elif op == ">=":
            passed = float(left) >= float(right)
        elif op == "<=":
            passed = float(left) <= float(right)
        else:
            return False, f"不支持的操作符: {op}"
        return passed, f"{left} {op} {right} → {passed}"
    except (ValueError, TypeError) as e:
        return False, f"条件求值错误: {e}"


class ApiExecutor:
    """基于 httpx 的 HTTP 请求执行器。"""

    async def execute(
        self,
        request: dict,
        variables: dict | None = None,
        base_url: str = "",
    ) -> dict:
        """执行单个 HTTP 请求。

        Args:
            request: ApiRequest 配置
            variables: 环境变量 + 已提取变量
            base_url: 项目 base URL（拼接到 url 前面）

        Returns:
            ExecutionResult 字典
        """
        variables = variables or {}
        all_missing: list[str] = []

        # 1. 变量替换
        raw_url = request.get("url", "")
        url, missing = substitute_variables(raw_url, variables)
        all_missing.extend(missing)
        if base_url and not url.startswith(("http://", "https://")):
            url = base_url.rstrip("/") + "/" + url.lstrip("/")

        headers, missing = _substitute_dict(request.get("headers", {}), variables)
        all_missing.extend(missing)
        params, missing = _substitute_dict(request.get("params", {}), variables)
        all_missing.extend(missing)

        method = request.get("method", "GET").upper()

        # 2. Body 处理
        body_config = request.get("body", {})
        body_type = body_config.get("type", "none")
        body_content = body_config.get("content", "")
        req_headers: dict[str, str] = dict(headers)
        req_content: Any = None

        if body_type == "json":
            replaced_json, missing = substitute_variables(body_content, variables)
            all_missing.extend(missing)
            try:
                req_content = json.loads(replaced_json)
            except json.JSONDecodeError:
                req_content = replaced_json
            req_headers.setdefault("Content-Type", "application/json")
        elif body_type == "form":
            # content 存储为 JSON: {"key": "value"}
            try:
                form_data = json.loads(body_content) if body_content else {}
            except json.JSONDecodeError:
                form_data = {}
            replaced_form, missing = _substitute_dict(
                {k: str(v) for k, v in form_data.items()}, variables
            )
            all_missing.extend(missing)
            req_content = replaced_form
        elif body_type in ("text", "raw"):
            req_content, missing = substitute_variables(body_content, variables)
            all_missing.extend(missing)
            if body_type == "text":
                req_headers.setdefault("Content-Type", "text/plain")

        # 3. Auth 处理
        auth = request.get("auth", {})
        auth_type = auth.get("type", "none")
        if auth_type == "bearer":
            token, missing = substitute_variables(auth.get("token", ""), variables)
            all_missing.extend(missing)
            req_headers["Authorization"] = f"Bearer {token}"
        elif auth_type == "basic":
            username, missing = substitute_variables(auth.get("username", ""), variables)
            all_missing.extend(missing)
            password, missing = substitute_variables(auth.get("password", ""), variables)
            all_missing.extend(missing)
            req_content_basic = None
            if req_content is not None:
                req_content_basic = req_content
            # httpx 的 auth 参数
            try:
                client_auth = httpx.BasicAuth(username, password)
            except Exception:
                client_auth = None
        elif auth_type == "apikey":
            key, missing = substitute_variables(auth.get("key", "X-API-Key"), variables)
            all_missing.extend(missing)
            value, missing = substitute_variables(auth.get("value", ""), variables)
            all_missing.extend(missing)
            if auth.get("addTo", "header") == "header":
                req_headers[key] = value
            else:
                params[key] = value

        # 4. 发送请求
        start_time = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT) as client:
                kwargs: dict[str, Any] = {
                    "method": method,
                    "url": url,
                    "headers": req_headers,
                    "params": params,
                }
                # 按类型设置请求体参数
                if body_type == "json" and req_content is not None:
                    kwargs["json"] = req_content
                elif body_type == "form" and req_content is not None:
                    kwargs["data"] = req_content
                elif body_type in ("text", "raw") and req_content is not None:
                    kwargs["content"] = req_content

                # basic auth
                if auth_type == "basic":
                    try:
                        kwargs["auth"] = httpx.BasicAuth(
                            auth.get("username", ""), auth.get("password", "")
                        )
                    except Exception:
                        pass

                resp = await client.request(**kwargs)

            elapsed_ms = (time.monotonic() - start_time) * 1000

            # 响应处理
            resp_headers = dict(resp.headers)
            try:
                resp_body = resp.text
            except Exception:
                resp_body = ""

            # 5. 变量提取
            extracted: dict[str, str] = {}
            for extractor in request.get("extractors", []):
                value = _run_extractor(extractor, resp.status_code, resp_headers, resp_body)
                if value is not None:
                    extracted[extractor.get("variable_name", "")] = value
                    variables[extractor.get("variable_name", "")] = value

            # 6. 断言
            assertion_results = []
            for assertion in request.get("assertions", []):
                result = _run_assertion(assertion, resp.status_code, resp_headers, resp_body, elapsed_ms)
                assertion_results.append(result)

            passed_count = sum(1 for r in assertion_results if r["passed"])

            return {
                "request_id": request.get("id", ""),
                "request_name": request.get("name", ""),
                "method": method,
                "url": url,
                "status_code": resp.status_code,
                "reason": resp.reason_phrase,
                "headers": resp_headers,
                "body": resp_body,
                "time_ms": round(elapsed_ms, 1),
                "assertions": assertion_results,
                "assertions_passed": passed_count,
                "assertions_total": len(assertion_results),
                "extracted_variables": extracted,
                "error": "",
            }

        except httpx.TimeoutException:
            elapsed_ms = (time.monotonic() - start_time) * 1000
            return {
                "request_id": request.get("id", ""),
                "request_name": request.get("name", ""),
                "method": method,
                "url": url,
                "status_code": 0,
                "reason": "Timeout",
                "headers": {},
                "body": "",
                "time_ms": round(elapsed_ms, 1),
                "assertions": [],
                "assertions_passed": 0,
                "assertions_total": 0,
                "extracted_variables": {},
                "error": f"请求超时（{_DEFAULT_TIMEOUT}s）",
            }
        except Exception as e:
            elapsed_ms = (time.monotonic() - start_time) * 1000
            return {
                "request_id": request.get("id", ""),
                "request_name": request.get("name", ""),
                "method": method,
                "url": url,
                "status_code": 0,
                "reason": "Error",
                "headers": {},
                "body": "",
                "time_ms": round(elapsed_ms, 1),
                "assertions": [],
                "assertions_passed": 0,
                "assertions_total": 0,
                "extracted_variables": {},
                "error": str(e),
            }

    async def run_sequence(
        self,
        sequence: dict,
        project: dict,
        env_id: str | None = None,
        run_inputs: dict[str, str] | None = None,
    ) -> list[dict]:
        """顺序执行编排序列。

        增强功能：
        - 编排入参注入：将 run_inputs 合并到全局变量池（key 为 inputs.xxx）
        - 步骤依赖检查：依赖步骤失败/跳过时自动跳过
        - 条件表达式求值：满足条件才执行
        - 步骤级出参映射：从响应提取值到全局变量池
        - 错误策略：stop=中断，continue=继续
        """
        # 构建初始变量池
        variables: dict[str, str] = {}
        environments = project.get("environments", [])
        if env_id:
            for env in environments:
                if env.get("id") == env_id:
                    variables.update(env.get("variables", {}))
                    break

        # 注入编排入参
        seq_inputs = sequence.get("inputs", [])
        input_values: dict[str, str] = {}
        run_inputs = run_inputs or {}
        for inp in seq_inputs:
            name = inp.get("name", "")
            if not name:
                continue
            val = run_inputs.get(name, inp.get("default", ""))
            input_values[name] = val
            variables[name] = val  # 直接放入变量池，可用 {{name}} 引用
        # 也以 inputs.xxx 形式暴露
        for k, v in input_values.items():
            variables[f"inputs.{k}"] = v

        # 全局错误策略
        global_on_error = sequence.get("on_error", "stop")

        # 构建 request_id → request 的查找表
        requests_map: dict[str, dict] = {}
        for req in project.get("requests", []):
            requests_map[req.get("id", "")] = req

        base_url = project.get("base_url", "")
        results: list[dict] = []

        # 跟踪步骤状态：step_id → "passed" | "failed" | "skipped"
        step_status: dict[str, str] = {}

        for idx, step in enumerate(sequence.get("steps", [])):
            step_id = step.get("id", "")
            request_id = step.get("request_id", "")
            step_name = ""
            req = requests_map.get(request_id)
            if req:
                step_name = req.get("name", "")

            def make_skipped(reason: str, cond_eval: str = "") -> dict:
                return {
                    "step_id": step_id,
                    "step_index": idx,
                    "request_id": request_id,
                    "request_name": step_name,
                    "result": None,
                    "skipped": True,
                    "skip_reason": reason,
                    "condition_eval": cond_eval,
                }

            # 1. 检查是否启用
            if not step.get("enabled", True):
                step_status[step_id] = "skipped"
                results.append(make_skipped("disabled"))
                continue

            # 2. 检查依赖
            depends_on = step.get("depends_on", [])
            dep_failed = False
            for dep_id in depends_on:
                dep_status = step_status.get(dep_id, "skipped")
                if dep_status != "passed":
                    dep_failed = True
                    break
            if dep_failed:
                step_status[step_id] = "skipped"
                results.append(make_skipped("dependency_failed"))
                continue

            # 3. 检查条件
            condition = step.get("condition", "")
            cond_passed, cond_eval = _evaluate_condition(condition, variables)
            if not cond_passed:
                step_status[step_id] = "skipped"
                results.append(make_skipped("condition_false", cond_eval))
                continue

            if not req:
                step_status[step_id] = "failed"
                results.append({
                    "step_id": step_id,
                    "step_index": idx,
                    "request_id": request_id,
                    "request_name": "",
                    "result": {
                        "request_id": request_id,
                        "request_name": "",
                        "method": "",
                        "url": "",
                        "status_code": 0,
                        "reason": "Not Found",
                        "headers": {},
                        "body": "",
                        "time_ms": 0,
                        "assertions": [],
                        "assertions_passed": 0,
                        "assertions_total": 0,
                        "extracted_variables": {},
                        "error": f"请求不存在: {request_id}",
                    },
                    "skipped": False,
                    "skip_reason": "",
                    "condition_eval": cond_eval,
                })
                # 错误策略
                on_error = step.get("on_error", global_on_error)
                if on_error == "stop":
                    break
                continue

            # 4. 构建步骤变量：全局变量池 + 步骤级 variable_overrides + input_mappings
            step_vars = dict(variables)
            # variable_overrides（简单模式）
            step_vars.update(step.get("variable_overrides", {}))
            # input_mappings（高级模式）：将 source 变量替换后注入 target
            for im in step.get("input_mappings", []):
                target = im.get("target", "")
                source = im.get("source", "")
                if target and source:
                    replaced_val, _ = substitute_variables(source, variables)
                    step_vars[target] = replaced_val

            # 5. 执行请求
            result = await self.execute(req, step_vars, base_url)

            # 6. 步骤级出参映射：从响应提取到全局变量池
            step_outputs: dict[str, str] = {}
            for om in step.get("output_mappings", []):
                out_name = om.get("name", "")
                if not out_name:
                    continue
                out_val = _run_extractor(
                    om,
                    result.get("status_code", 0),
                    result.get("headers", {}),
                    result.get("body", ""),
                )
                if out_val is not None:
                    step_outputs[out_name] = out_val
                    variables[out_name] = out_val

            # request 自身的 extractors 已经在 execute 中处理，变量已合并到 variables
            results.append({
                "step_id": step_id,
                "step_index": idx,
                "request_id": request_id,
                "request_name": req.get("name", ""),
                "result": result,
                "skipped": False,
                "skip_reason": "",
                "condition_eval": cond_eval,
            })

            # 提取变量合并到全局变量池（request extractors 的结果已在 execute 中合并）
            variables.update(result.get("extracted_variables", {}))

            # 判断步骤是否成功
            has_error = bool(result.get("error"))
            has_assertion_fail = result.get("assertions_total", 0) > 0 and result.get("assertions_passed", 0) < result.get("assertions_total", 0)
            step_success = not has_error and not has_assertion_fail

            if step_success:
                step_status[step_id] = "passed"
            else:
                step_status[step_id] = "failed"
                # 错误策略
                on_error = step.get("on_error", global_on_error)
                if on_error == "stop":
                    # 后续步骤标记为跳过
                    for remaining_idx in range(idx + 1, len(sequence.get("steps", []))):
                        remaining_step = sequence["steps"][remaining_idx]
                        remaining_id = remaining_step.get("id", "")
                        if step_status.get(remaining_id) != "skipped":
                            step_status[remaining_id] = "skipped"
                            results.append({
                                "step_id": remaining_id,
                                "step_index": remaining_idx,
                                "request_id": remaining_step.get("request_id", ""),
                                "request_name": requests_map.get(remaining_step.get("request_id", ""), {}).get("name", ""),
                                "result": None,
                                "skipped": True,
                                "skip_reason": "previous_step_stopped",
                                "condition_eval": "",
                            })
                    break

        return results


# 模块级单例
_executor: ApiExecutor | None = None


def get_executor() -> ApiExecutor:
    """获取 ApiExecutor 单例。"""
    global _executor
    if _executor is None:
        _executor = ApiExecutor()
    return _executor

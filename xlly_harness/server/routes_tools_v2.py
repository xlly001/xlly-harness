"""schema 驱动的工具路由 v2（纯增量模块；接线说明见下）。

设计目标
--------
四条路由共用同一个 schema 事实源（``_schema_for``）：
  GET  /v1/tools/v2              工具列表（名称/描述/必填/参数个数摘要）
  GET  /v1/tools/v2/detail      工具详情（完整 JSON Schema + 调用体 schema）
  POST /v1/tools/v2/validate    只校验不执行，失败返回**全量**结构化错误
  POST /v1/tools/v2/call        先按同一 schema 校验，通过后执行

为什么校验必须返回全量错误
--------------------------
只回第一条会让调用方"改一条、再撞下一条"，一个表单来回十几次。这里一次返回
``[{"path": "$.foo", "message": ..., "code": ...}, ...]``，顺序稳定：required
在前，properties 按 schema 声明顺序，数组按下标递增。

schema 来源与 T02
-----------------
本模块优先读取 ``tools.registry.TOOLS`` 中注册的 OpenAI function schema。
``core/tool_schema.py``（T02）尚未落地，所以自带最小生成器
（registry schema -> ``inspect.signature`` 兜底）。**等 T02 落地后改为引用**：
把 ``_schema_for`` / ``_signature_schema`` 换成 ``core.tool_schema.build(name)``
即可，四条路由、校验器与 OpenAPI 片段都不需要改动。

安全边界（重要）
----------------
``/v1/tools/v2/call`` 复用 ``registry.execute`` —— 不是旁路：权限闸门、计划模式
闸门、preflight、结果判定全部照旧生效。本模块只多做一件事：执行前用**同一份
schema** 校验参数，避免把注定 TypeError 的调用送进工具。

接线（只改 server/app.py，asgi.py 零改动）
-----------------------------------------
asgi.py 把请求原样交给 app.py 的 Handler，所以只需在 app.py 加 4 段分发：

GET 分支（现 ``if p == "/v1/tools":`` 附近）::

    if p == "/v1/tools/v2":
        from . import routes_tools_v2
        return self._ok(routes_tools_v2.list_tools(qs))
    if p == "/v1/tools/v2/detail":
        from . import routes_tools_v2
        return self._ok(routes_tools_v2.tool_detail(qs=qs))

POST 分支（现 ``if p == "/v1/tools/call":`` 附近）::

    if p == "/v1/tools/v2/validate":
        from . import routes_tools_v2
        return self._ok(routes_tools_v2.validate_tool(payload))
    if p == "/v1/tools/v2/call":
        from . import routes_tools_v2
        return self._ok(routes_tools_v2.call_tool(payload))

OpenAPI 片段：``export_openapi_fragment()`` 直接返回 dict，可被聚合器合并。

国际化：所有用户可见文案走 ``i18n`` key（``tools2.*``）。本模块自带完整
10 语种词条块，并在导入时按 key/语种 ``setdefault`` 进 ``i18n._MESSAGES``；
语种文件正式合并后本块自动退化为补缺操作，不覆盖既有官方译文。
"""

import inspect
import re
import time

from ..i18n import t as _ti18n

__all__ = [
    "ROUTES",
    "I18N_TERMS",
    "list_tools",
    "tool_detail",
    "validate_args",
    "validate_tool",
    "call_tool",
    "export_openapi_fragment",
]

OPENAPI_VERSION = "3.1.0"
API_VERSION = "2.0.0"
ROUTE_LIST = "/v1/tools/v2"
ROUTE_DETAIL = "/v1/tools/v2/detail"
ROUTE_VALIDATE = "/v1/tools/v2/validate"
ROUTE_CALL = "/v1/tools/v2/call"

#: 10 语种词条块。key 一律 ``tools2.*``；占位符在各语种必须保持一致。
I18N_TERMS = {
    "tools2.err.name_required": {"zh": "需要工具名", "en": "a tool name is required", "ja": "ツール名が必要です", "ko": "도구 이름이 필요합니다", "es": "se requiere el nombre de la herramienta", "fr": "un nom d'outil est requis", "de": "ein Werkzeugname ist erforderlich", "ru": "требуется имя инструмента", "pt": "é necessário o nome da ferramenta", "zh-TW": "需要工具名稱"},
    "tools2.err.unknown_tool": {"zh": "未知工具：{name}", "en": "Unknown tool: {name}", "ja": "不明なツール：{name}", "ko": "알 수 없는 도구: {name}", "es": "Herramienta desconocida: {name}", "fr": "Outil inconnu : {name}", "de": "Unbekanntes Werkzeug: {name}", "ru": "Неизвестный инструмент: {name}", "pt": "Ferramenta desconhecida: {name}", "zh-TW": "未知工具：{name}"},
    "tools2.err.args_not_object": {"zh": "参数必须是 JSON 对象，收到的是 {type}", "en": "args must be a JSON object, got {type}", "ja": "引数は JSON オブジェクトである必要があります（受信: {type}）", "ko": "인수는 JSON 객체여야 합니다(받은 값: {type})", "es": "args debe ser un objeto JSON; se recibió {type}", "fr": "args doit être un objet JSON ; reçu : {type}", "de": "args muss ein JSON-Objekt sein; erhalten: {type}", "ru": "args должен быть объектом JSON; получено: {type}", "pt": "args deve ser um objeto JSON; recebido: {type}", "zh-TW": "參數必須是 JSON 物件，收到的是 {type}"},
    "tools2.err.invalid_args": {"zh": "参数校验未通过（{count} 项）", "en": "Argument validation failed ({count} issue(s))", "ja": "引数の検証に失敗しました（{count} 件）", "ko": "인수 검증에 실패했습니다({count}건)", "es": "La validación de argumentos falló ({count} problema(s))", "fr": "La validation des arguments a échoué ({count} problème(s))", "de": "Argumentvalidierung fehlgeschlagen ({count} Problem(e))", "ru": "Проверка аргументов не пройдена ({count} ошибок)", "pt": "A validação de argumentos falhou ({count} problema(s))", "zh-TW": "參數校驗未通過（{count} 項）"},
    "tools2.err.call_failed": {"zh": "工具调用失败：{err}", "en": "Tool call failed: {err}", "ja": "ツール呼び出しに失敗しました：{err}", "ko": "도구 호출 실패: {err}", "es": "La llamada a la herramienta falló: {err}", "fr": "L'appel de l'outil a échoué : {err}", "de": "Werkzeugaufruf fehlgeschlagen: {err}", "ru": "Вызов инструмента не удался: {err}", "pt": "A chamada da ferramenta falhou: {err}", "zh-TW": "工具呼叫失敗：{err}"},
    "tools2.err.list_failed": {"zh": "读取工具列表失败：{err}", "en": "Failed to read the tool list: {err}", "ja": "ツール一覧の取得に失敗しました：{err}", "ko": "도구 목록을 읽지 못했습니다: {err}", "es": "No se pudo leer la lista de herramientas: {err}", "fr": "Impossible de lire la liste des outils : {err}", "de": "Werkzeugliste konnte nicht gelesen werden: {err}", "ru": "Не удалось прочитать список инструментов: {err}", "pt": "Falha ao ler a lista de ferramentas: {err}", "zh-TW": "讀取工具列表失敗：{err}"},
    "tools2.err.bad_scope": {"zh": "未知的列举范围：{scope}（可选 all / active）", "en": "Unknown listing scope: {scope} (all / active)", "ja": "不明な一覧範囲：{scope}（all / active）", "ko": "알 수 없는 목록 범위: {scope}(all / active)", "es": "Ámbito de listado desconocido: {scope} (all / active)", "fr": "Portée de liste inconnue : {scope} (all / active)", "de": "Unbekannter Listenbereich: {scope} (all / active)", "ru": "Неизвестная область списка: {scope} (all / active)", "pt": "Escopo de listagem desconhecido: {scope} (all / active)", "zh-TW": "未知的列舉範圍：{scope}（可選 all / active）"},
    "tools2.val.type": {"zh": "参数 {path} 应为 {expected}，实际是 {actual}", "en": "{path} must be {expected}, got {actual}", "ja": "{path} は {expected} である必要があります（実際: {actual}）", "ko": "{path}은(는) {expected}이어야 합니다(실제: {actual})", "es": "{path} debe ser {expected}; se obtuvo {actual}", "fr": "{path} doit être {expected} ; obtenu : {actual}", "de": "{path} muss {expected} sein; erhalten: {actual}", "ru": "{path} должен быть {expected}; получено {actual}", "pt": "{path} deve ser {expected}; recebido {actual}", "zh-TW": "參數 {path} 應為 {expected}，實際是 {actual}"},
    "tools2.val.required": {"zh": "缺少必填参数 {path}", "en": "Missing required parameter {path}", "ja": "必須パラメータ {path} がありません", "ko": "필수 매개변수 {path}이(가) 없습니다", "es": "Falta el parámetro obligatorio {path}", "fr": "Paramètre obligatoire manquant : {path}", "de": "Erforderlicher Parameter fehlt: {path}", "ru": "Отсутствует обязательный параметр {path}", "pt": "Falta o parâmetro obrigatório {path}", "zh-TW": "缺少必填參數 {path}"},
    "tools2.val.enum": {"zh": "参数 {path} 的取值不在允许范围内：{allowed}", "en": "{path} is not one of the allowed values: {allowed}", "ja": "{path} の値が許可範囲外です：{allowed}", "ko": "{path} 값이 허용 범위를 벗어났습니다: {allowed}", "es": "El valor de {path} no está entre los permitidos: {allowed}", "fr": "La valeur de {path} n'est pas autorisée : {allowed}", "de": "Der Wert von {path} ist nicht zulässig: {allowed}", "ru": "Значение {path} вне допустимого диапазона: {allowed}", "pt": "O valor de {path} não está entre os permitidos: {allowed}", "zh-TW": "參數 {path} 的取值不在允許範圍內：{allowed}"},
    "tools2.val.minimum": {"zh": "参数 {path} 不能小于 {limit}", "en": "{path} must be at least {limit}", "ja": "{path} は {limit} 以上である必要があります", "ko": "{path}은(는) {limit} 이상이어야 합니다", "es": "{path} debe ser al menos {limit}", "fr": "{path} doit être au moins {limit}", "de": "{path} muss mindestens {limit} sein", "ru": "{path} должен быть не меньше {limit}", "pt": "{path} deve ser pelo menos {limit}", "zh-TW": "參數 {path} 不能小於 {limit}"},
    "tools2.val.maximum": {"zh": "参数 {path} 不能大于 {limit}", "en": "{path} must be at most {limit}", "ja": "{path} は {limit} 以下である必要があります", "ko": "{path}은(는) {limit} 이하여야 합니다", "es": "{path} debe ser como máximo {limit}", "fr": "{path} doit être au plus {limit}", "de": "{path} muss höchstens {limit} sein", "ru": "{path} должен быть не больше {limit}", "pt": "{path} deve ser no máximo {limit}", "zh-TW": "參數 {path} 不能大於 {limit}"},
    "tools2.val.min_length": {"zh": "参数 {path} 长度不能小于 {limit}", "en": "{path} must be at least {limit} character(s)", "ja": "{path} は {limit} 文字以上である必要があります", "ko": "{path}은(는) {limit}자 이상이어야 합니다", "es": "{path} debe tener al menos {limit} carácter(es)", "fr": "{path} doit contenir au moins {limit} caractère(s)", "de": "{path} muss mindestens {limit} Zeichen haben", "ru": "{path} должен содержать не меньше {limit} символов", "pt": "{path} deve ter pelo menos {limit} caractere(s)", "zh-TW": "參數 {path} 長度不能小於 {limit}"},
    "tools2.val.max_length": {"zh": "参数 {path} 长度不能大于 {limit}", "en": "{path} must be at most {limit} character(s)", "ja": "{path} は {limit} 文字以下である必要があります", "ko": "{path}은(는) {limit}자 이하여야 합니다", "es": "{path} debe tener como máximo {limit} carácter(es)", "fr": "{path} doit contenir au plus {limit} caractère(s)", "de": "{path} darf höchstens {limit} Zeichen haben", "ru": "{path} должен содержать не больше {limit} символов", "pt": "{path} deve ter no máximo {limit} caractere(s)", "zh-TW": "參數 {path} 長度不能大於 {limit}"},
    "tools2.val.pattern": {"zh": "参数 {path} 不符合格式：{pattern}", "en": "{path} does not match the pattern: {pattern}", "ja": "{path} が形式に一致しません：{pattern}", "ko": "{path}이(가) 형식과 일치하지 않습니다: {pattern}", "es": "{path} no coincide con el patrón: {pattern}", "fr": "{path} ne correspond pas au modèle : {pattern}", "de": "{path} entspricht nicht dem Muster: {pattern}", "ru": "{path} не соответствует шаблону: {pattern}", "pt": "{path} não corresponde ao padrão: {pattern}", "zh-TW": "參數 {path} 不符合格式：{pattern}"},
    "tools2.val.additional": {"zh": "出现未声明的参数 {path}", "en": "Unexpected parameter {path}", "ja": "宣言されていないパラメータ {path} があります", "ko": "선언되지 않은 매개변수 {path}이(가) 있습니다", "es": "Parámetro no declarado {path}", "fr": "Paramètre non déclaré {path}", "de": "Nicht deklarierter Parameter {path}", "ru": "Необъявленный параметр {path}", "pt": "Parâmetro não declarado {path}", "zh-TW": "出現未宣告的參數 {path}"},
    "tools2.schema.issue.path.desc": {"zh": "JSON Pointer 风格路径，如 $.args.count", "en": "JSON-Pointer style path, e.g. $.args.count", "ja": "JSON Pointer 形式のパス（例: $.args.count）", "ko": "JSON Pointer 형식 경로(예: $.args.count)", "es": "Ruta estilo JSON Pointer, p. ej. $.args.count", "fr": "Chemin de type JSON Pointer, par ex. $.args.count", "de": "Pfad im JSON-Pointer-Stil, z. B. $.args.count", "ru": "Путь в стиле JSON Pointer, например $.args.count", "pt": "Caminho no estilo JSON Pointer, por exemplo $.args.count", "zh-TW": "JSON Pointer 風格路徑，如 $.args.count"},
    "tools2.schema.toolcall.args.desc": {"zh": "按目标工具的 parameters schema 校验", "en": "Validated against the target tool's parameters schema", "ja": "対象ツールの parameters schema に基づいて検証", "ko": "대상 도구의 parameters schema에 따라 검증", "es": "Se valida según el schema parameters de la herramienta destino", "fr": "Validé selon le schema parameters de l'outil cible", "de": "Wird gegen das parameters-Schema des Zielwerkzeugs validiert", "ru": "Проверяется по schema parameters целевого инструмента", "pt": "Validado conforme o schema parameters da ferramenta de destino", "zh-TW": "按目標工具的 parameters schema 校驗"},
    "tools2.openapi.title": {"zh": "XLLY 工具路由 v2", "en": "XLLY Tool Routes v2", "ja": "XLLY ツールルート v2", "ko": "XLLY 도구 라우트 v2", "es": "Rutas de herramientas XLLY v2", "fr": "Routes d'outils XLLY v2", "de": "XLLY-Werkzeugrouten v2", "ru": "Маршруты инструментов XLLY v2", "pt": "Rotas de ferramentas XLLY v2", "zh-TW": "XLLY 工具路由 v2"},
    "tools2.openapi.description": {"zh": "以工具 schema 为唯一事实源的工具发现、参数校验与调用接口。", "en": "Tool discovery, argument validation, and invocation APIs backed by a single tool-schema source of truth.", "ja": "ツール schema を唯一の信頼できる情報源とする、ツール検出・引数検証・呼び出し API。", "ko": "도구 schema를 단일 진실 원천으로 하는 도구 탐색·인수 검증·호출 API.", "es": "API de descubrimiento, validación de argumentos e invocación de herramientas basada en un único origen de verdad (el schema).", "fr": "API de découverte, validation d'arguments et invocation d'outils fondée sur une source unique de vérité : le schema.", "de": "APIs zur Werkzeugerkennung, Argumentvalidierung und -ausführung auf Basis einer einzigen Schema-Wahrheitsquelle.", "ru": "API обнаружения инструментов, проверки аргументов и вызова на основе единого источника истины — schema.", "pt": "APIs de descoberta, validação de argumentos e invocação de ferramentas com o schema como única fonte de verdade.", "zh-TW": "以工具 schema 為唯一事實來源的工具探索、參數校驗與呼叫介面。"},
    "tools2.openapi.tag": {"zh": "工具 v2", "en": "Tools v2", "ja": "ツール v2", "ko": "도구 v2", "es": "Herramientas v2", "fr": "Outils v2", "de": "Werkzeuge v2", "ru": "Инструменты v2", "pt": "Ferramentas v2", "zh-TW": "工具 v2"},
    "tools2.route.list.summary": {"zh": "列出工具及 schema 摘要", "en": "List tools with schema summaries", "ja": "ツールと schema 概要を一覧表示", "ko": "도구 및 schema 요약 목록", "es": "Listar herramientas con resúmenes de schema", "fr": "Lister les outils avec un résumé de schema", "de": "Werkzeuge mit Schema-Zusammenfassung auflisten", "ru": "Список инструментов с краткими схемами", "pt": "Listar ferramentas com resumos de schema", "zh-TW": "列出工具及 schema 摘要"},
    "tools2.route.detail.summary": {"zh": "工具详情（完整 schema）", "en": "Tool detail (full schema)", "ja": "ツール詳細（完全な schema）", "ko": "도구 상세(전체 schema)", "es": "Detalle de la herramienta (schema completo)", "fr": "Détail de l'outil (schema complet)", "de": "Werkzeugdetails (vollständiges Schema)", "ru": "Детали инструмента (полная schema)", "pt": "Detalhe da ferramenta (schema completo)", "zh-TW": "工具詳情（完整 schema）"},
    "tools2.route.validate.summary": {"zh": "按 schema 校验参数", "en": "Validate arguments against the schema", "ja": "schema に基づいて引数を検証", "ko": "schema에 따라 인수 검증", "es": "Validar argumentos según el schema", "fr": "Valider les arguments selon le schema", "de": "Argumente anhand des Schemas validieren", "ru": "Проверить аргументы по schema", "pt": "Validar argumentos conforme o schema", "zh-TW": "按 schema 校驗參數"},
    "tools2.route.call.summary": {"zh": "按 schema 校验后调用工具", "en": "Validate then invoke the tool", "ja": "schema で検証してからツールを呼び出す", "ko": "schema 검증 후 도구 호출", "es": "Validar y luego invocar la herramienta", "fr": "Valider puis invoquer l'outil", "de": "Validieren und dann das Werkzeug aufrufen", "ru": "Проверить и затем вызвать инструмент", "pt": "Validar e então invocar a ferramenta", "zh-TW": "按 schema 校驗後呼叫工具"},
    "tools2.param.scope.desc": {"zh": "列举范围：all=全部已注册，active=当前已激活", "en": "Listing scope: all=everything registered, active=currently enabled", "ja": "一覧範囲：all=登録済み全体、active=現在有効", "ko": "목록 범위: all=등록 전체, active=현재 활성", "es": "Ámbito: all=todo lo registrado, active=habilitado ahora", "fr": "Portée : all=tout ce qui est enregistré, active=activé actuellement", "de": "Bereich: all=alles Registrierte, active=aktuell aktiviert", "ru": "Область: all=все зарегистрированные, active=сейчас включённые", "pt": "Escopo: all=tudo registrado, active=habilitado agora", "zh-TW": "列舉範圍：all=全部已註冊，active=目前已啟用"},
    "tools2.param.q.desc": {"zh": "按名称或描述过滤（不区分大小写）", "en": "Filter by name or description (case-insensitive)", "ja": "名前または説明で絞り込み（大文字小文字を区別しない）", "ko": "이름 또는 설명으로 필터(대소문자 무시)", "es": "Filtrar por nombre o descripción (sin distinguir mayúsculas)", "fr": "Filtrer par nom ou description (insensible à la casse)", "de": "Nach Name oder Beschreibung filtern (Groß-/Kleinschreibung egal)", "ru": "Фильтр по имени или описанию (без учёта регистра)", "pt": "Filtrar por nome ou descrição (sem diferenciar maiúsculas)", "zh-TW": "按名稱或描述過濾（不分大小寫）"},
    "tools2.param.name.desc": {"zh": "工具名（支持别名）", "en": "Tool name (aliases supported)", "ja": "ツール名（別名対応）", "ko": "도구 이름(별칭 지원)", "es": "Nombre de la herramienta (admite alias)", "fr": "Nom de l'outil (alias pris en charge)", "de": "Werkzeugname (Aliase unterstützt)", "ru": "Имя инструмента (псевдонимы поддерживаются)", "pt": "Nome da ferramenta (aliases suportados)", "zh-TW": "工具名稱（支援別名）"},
    "tools2.body.args.desc": {"zh": "工具参数对象，按 schema 校验", "en": "Tool argument object, validated against the schema", "ja": "schema で検証されるツール引数オブジェクト", "ko": "schema로 검증되는 도구 인수 객체", "es": "Objeto de argumentos validado según el schema", "fr": "Objet d'arguments validé selon le schema", "de": "Argumentobjekt, gegen das Schema validiert", "ru": "Объект аргументов, проверяемый по schema", "pt": "Objeto de argumentos validado conforme o schema", "zh-TW": "工具參數物件，按 schema 校驗"},
    "tools2.body.payload.desc": {"zh": "调用体：name + args", "en": "Payload: name + args", "ja": "呼び出し本体：name + args", "ko": "호출 본문: name + args", "es": "Cuerpo: name + args", "fr": "Corps : name + args", "de": "Nutzlast: name + args", "ru": "Тело: name + args", "pt": "Corpo: name + args", "zh-TW": "呼叫本體：name + args"},
    "tools2.resp.ok": {"zh": "成功", "en": "Success", "ja": "成功", "ko": "성공", "es": "Correcto", "fr": "Succès", "de": "Erfolg", "ru": "Успех", "pt": "Sucesso", "zh-TW": "成功"},
    "tools2.resp.bad_request": {"zh": "请求或参数不合法", "en": "Invalid request or arguments", "ja": "リクエストまたは引数が不正", "ko": "요청 또는 인수가 올바르지 않음", "es": "Solicitud o argumentos no válidos", "fr": "Requête ou arguments invalides", "de": "Ungültige Anfrage oder Argumente", "ru": "Некорректный запрос или аргументы", "pt": "Solicitação ou argumentos inválidos", "zh-TW": "請求或參數不合法"},
    "tools2.resp.not_found": {"zh": "工具不存在", "en": "Tool not found", "ja": "ツールが存在しません", "ko": "도구가 존재하지 않습니다", "es": "Herramienta no encontrada", "fr": "Outil introuvable", "de": "Werkzeug nicht gefunden", "ru": "Инструмент не найден", "pt": "Ferramenta não encontrada", "zh-TW": "工具不存在"},
    "tools2.resp.server_error": {"zh": "服务端异常", "en": "Server error", "ja": "サーバーエラー", "ko": "서버 오류", "es": "Error del servidor", "fr": "Erreur du serveur", "de": "Serverfehler", "ru": "Ошибка сервера", "pt": "Erro do servidor", "zh-TW": "伺服器異常"},
}


def _register_terms():
    """把词条块补进 ``i18n._MESSAGES``（缺 key / 缺语种才补，不覆盖官方译文）。"""
    try:
        from .. import i18n as _i18n
        catalog = getattr(_i18n, "_MESSAGES", None)
        if not isinstance(catalog, dict):
            return
        for key, item in I18N_TERMS.items():
            slot = catalog.setdefault(key, {})
            if isinstance(slot, dict):
                for lang, text in item.items():
                    slot.setdefault(lang, text)
    except Exception:                                       # noqa: BLE001
        # i18n 尚未初始化不应该阻断路由模块导入；词条块已在源码里可查。
        return


_register_terms()


def _t(key, **kwargs):
    return _ti18n(key, **kwargs)


def _q1(qs, key, default=""):
    """从 ``{key: [value]}`` 形式的查询串里取第一个值（类型不安全输入一律兜底）。"""
    if not isinstance(qs, dict):
        return default
    value = qs.get(key, default)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else default
    return value


def _s(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return str(value)


def _registry():
    from ..tools import registry
    return registry


def _annotation_type(annotation):
    origin = getattr(annotation, "__origin__", annotation)
    if origin is int:
        return "integer"
    if origin is float:
        return "number"
    if origin is bool:
        return "boolean"
    if origin is dict:
        return "object"
    if origin in (list, tuple, set):
        return "array"
    return "string"


def _signature_schema(name, fn):
    """T02 未落地时的兜底：从函数签名生成最小 JSON Schema。"""
    props, required = {}, []
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        sig = None
    if sig is not None:
        for pname, param in sig.parameters.items():
            if pname in ("self", "cls"):
                continue
            if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
                continue
            props[pname] = {"type": _annotation_type(param.annotation)}
            if param.default is inspect.Parameter.empty:
                required.append(pname)
    doc = (getattr(fn, "__doc__", "") or "").strip()
    desc = doc.splitlines()[0].strip() if doc else name
    schema = {
        "name": name,
        "description": desc,
        "parameters": {"type": "object", "properties": props, "required": required},
    }
    timeout = getattr(fn, "_tool_timeout", None)
    if timeout is not None:
        try:
            schema["x-timeout-seconds"] = float(timeout)
        except (TypeError, ValueError):
            pass
    return schema


def _schema_for(name):
    """四条路由的唯一 schema 入口，返回 ``(real, schema, source)``。

    source ∈ {"registry", "signature"}。**等 T02 落地后改为引用**
    ``core/tool_schema``：只需把本函数体替换成
    ``return core.tool_schema.build(name)``，调用方无需改动。
    """
    try:
        reg = _registry()
    except Exception:                                       # noqa: BLE001
        # 注册表不可导入时按"未知工具"处理，由路由返回可读的 404，而不是断开连接。
        return None, None, ""
    aliases = getattr(reg, "TOOL_ALIASES", {}) or {}
    real = aliases.get(name, name) if isinstance(aliases, dict) else name
    for item in getattr(reg, "TOOLS", []) or []:
        fn = item.get("function") if isinstance(item, dict) else None
        if not isinstance(fn, dict) or fn.get("name") != real:
            continue
        schema = dict(fn)
        schema.setdefault("description", "")
        params = schema.get("parameters")
        if not isinstance(params, dict):
            params = {"type": "object", "properties": {}, "required": []}
        params = dict(params)
        if not isinstance(params.get("properties"), dict):
            params["properties"] = {}
        if not isinstance(params.get("required"), list):
            params["required"] = []
        schema["parameters"] = params
        return real, schema, "registry"
    fn_obj = (getattr(reg, "TOOL_MAP", {}) or {}).get(real)
    if callable(fn_obj):
        return real, _signature_schema(real, fn_obj), "signature"
    return None, None, ""


def _aliases_of(real):
    try:
        table = getattr(_registry(), "TOOL_ALIASES", {}) or {}
    except Exception:                                       # noqa: BLE001
        return []
    if not isinstance(table, dict):
        return []
    return sorted(k for k, v in table.items() if v == real)


def _is_core(name):
    try:
        from ..tools.registry import CORE_TOOLS
    except Exception:                                       # noqa: BLE001
        return False
    return name in CORE_TOOLS


def _summary(name, schema, source):
    params = schema.get("parameters") or {}
    props = params.get("properties") or {}
    required = params.get("required") or []
    desc = _s(schema.get("description"))
    title = desc.splitlines()[0].strip() if desc else name
    return {
        "name": name,
        "title": title,
        "description": desc,
        "parameter_count": len(props),
        "required": list(required),
        "source": source,
        "core": _is_core(name),
        "aliases": _aliases_of(name),
    }


def list_tools(qs=None):
    """GET /v1/tools/v2 —— 只读列举，字段全部来自同一份 schema。"""
    scope = _s(_q1(qs, "scope", "all")).strip().lower() or "all"
    keyword = _s(_q1(qs, "q", "")).strip().lower()
    if scope not in ("all", "active"):
        message = _t("tools2.err.bad_scope", scope=scope)
        return {
            "ok": False,
            "errors": [{"path": "$.scope", "message": message, "code": "enum"}],
            "error_count": 1,
            "error": message,
        }, 400
    try:
        reg = _registry()
        names = reg.list_names() if scope == "active" else reg.list_all_names()
    except Exception as exc:                                # noqa: BLE001
        message = _t("tools2.err.list_failed",
                     err="%s: %s" % (type(exc).__name__, exc))
        return {"ok": False, "error": message}, 500
    tools = []
    for name in sorted(names):
        real, schema, source = _schema_for(name)
        if not schema:
            continue
        item = _summary(real, schema, source)
        haystack = (real + " " + item["description"]).lower()
        if keyword and keyword not in haystack:
            continue
        tools.append(item)
    return {"ok": True, "scope": scope, "count": len(tools), "tools": tools}, 200


def _detail_payload(name, real, schema, source):
    params = schema.get("parameters") or {}
    return {
        "name": name,
        "resolved_name": real,
        "title": _summary(real, schema, source)["title"],
        "description": _s(schema.get("description")),
        "source": source,
        "core": _is_core(real),
        "aliases": _aliases_of(real),
        "parameters": params,
        "call_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "const": real},
                "args": params,
            },
            "required": ["name", "args"],
            "additionalProperties": False,
        },
    }


def tool_detail(name="", qs=None):
    """GET /v1/tools/v2/detail —— 完整 schema + 可直接用于 /call 的请求体 schema。"""
    if isinstance(name, dict) and qs is None:
        qs, name = name, ""
    if not name:
        name = _s(_q1(qs, "name", ""))
    name = _s(name).strip()
    if not name:
        message = _t("tools2.err.name_required")
        return {
            "ok": False,
            "errors": [{"path": "$.name", "message": message, "code": "required"}],
            "error_count": 1,
            "error": message,
        }, 400
    real, schema, source = _schema_for(name)
    if not schema:
        message = _t("tools2.err.unknown_tool", name=name)
        return {
            "ok": False,
            "errors": [{"path": "$.name", "message": message, "code": "unknown_tool"}],
            "error_count": 1,
            "error": message,
        }, 404
    return {"ok": True, "tool": _detail_payload(name, real, schema, source)}, 200


def _prepare(payload):
    """公共前置：解析 name/args 并取 schema。返回 (错误体, 上下文, 状态码)。"""
    if not isinstance(payload, dict):
        payload = {}
    name = _s(payload.get("name")).strip()
    if not name:
        message = _t("tools2.err.name_required")
        body = {
            "ok": False,
            "errors": [{"path": "$.name", "message": message, "code": "required"}],
            "error_count": 1,
            "error": message,
        }
        return body, None, 400
    real, schema, _source = _schema_for(name)
    if not schema:
        message = _t("tools2.err.unknown_tool", name=name)
        body = {
            "ok": False,
            "tool": name,
            "errors": [{"path": "$.name", "message": message, "code": "unknown_tool"}],
            "error_count": 1,
            "error": message,
        }
        return body, None, 404
    args = payload.get("args", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        message = _t("tools2.err.args_not_object", type=type(args).__name__)
        body = {
            "ok": False,
            "tool": name,
            "resolved_name": real,
            "errors": [{"path": "$.args", "message": message, "code": "type"}],
            "error_count": 1,
            "error": message,
        }
        return body, None, 400
    return None, (name, real, schema, args), 0


def validate_tool(payload):
    """POST /v1/tools/v2/validate —— 只校验不执行；失败返回全量错误。"""
    body, ctx, status = _prepare(payload)
    if body is not None:
        return body, status
    name, real, schema, args = ctx
    errors = validate_args(schema.get("parameters") or {}, args)
    result = {
        "ok": not errors,
        "tool": name,
        "resolved_name": real,
        "errors": errors,
        "error_count": len(errors),
    }
    if errors:
        result["error"] = _t("tools2.err.invalid_args", count=len(errors))
        return result, 400
    return result, 200


def call_tool(payload):
    """POST /v1/tools/v2/call —— 同一份 schema 先校验，通过后走 registry.execute。

    工具自身执行失败时返回 200 + ``ok=false``（路由调用是成功的，失败在内层）；
    只有路由前置/服务端异常才返回 4xx/5xx。
    """
    body, ctx, status = _prepare(payload)
    if body is not None:
        return body, status
    name, real, schema, args = ctx
    errors = validate_args(schema.get("parameters") or {}, args)
    if errors:
        return {
            "ok": False,
            "tool": name,
            "resolved_name": real,
            "errors": errors,
            "error_count": len(errors),
            "error": _t("tools2.err.invalid_args", count=len(errors)),
        }, 400
    started = time.monotonic()
    try:
        from ..tools.registry import execute, result_ok
        result = execute(real, args)
        text = _s(result)
        ok = bool(result_ok(result))
    except Exception as exc:                                # noqa: BLE001
        message = _t("tools2.err.call_failed",
                     err="%s: %s" % (type(exc).__name__, exc))
        return {"ok": False, "tool": name, "resolved_name": real,
                "error": message, "errors": [], "error_count": 0}, 500
    elapsed_ms = int((time.monotonic() - started) * 1000)
    return {
        "ok": ok,
        "tool": name,
        "resolved_name": real,
        "result": text,
        "elapsed_ms": elapsed_ms,
        "error_count": 0,
        "errors": [],
    }, 200


def _err(errors, path, code, message):
    errors.append({"path": path, "message": message, "code": code})


def _as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _type_matches(value, typ):
    if typ == "null":
        return value is None
    if typ == "boolean":
        return isinstance(value, bool)
    if typ == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        num = _as_number(value)
        return num is not None and float(num).is_integer()
    if typ == "number":
        return _as_number(value) is not None
    if typ == "string":
        return isinstance(value, str)
    if typ == "array":
        return isinstance(value, (list, tuple))
    if typ == "object":
        return isinstance(value, dict)
    return True


def _json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _bound(schema, key):
    value = schema.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _check_object(value, schema, path, errors, depth):
    props = schema.get("properties")
    props = props if isinstance(props, dict) else {}
    required = schema.get("required")
    required = required if isinstance(required, list) else []
    for key in required:
        if not isinstance(key, str):
            continue
        child = "%s.%s" % (path, key)
        if key not in value:
            _err(errors, child, "required", _t("tools2.val.required", path=child))
    for key, subschema in props.items():
        if key in value:
            _check_value(value[key], subschema, "%s.%s" % (path, key), errors, depth + 1)
    if schema.get("additionalProperties") is False:
        for key in value:
            if key not in props:
                child = "%s.%s" % (path, key)
                _err(errors, child, "additional",
                     _t("tools2.val.additional", path=child))


def _check_value(value, schema, path, errors, depth=0):
    """递归校验一份 JSON Schema 子集；所有失败都 append，不提前返回。"""
    if depth > 32 or not isinstance(schema, dict):
        return
    typ = schema.get("type")
    if isinstance(typ, list):
        if typ and not any(_type_matches(value, t) for t in typ):
            _err(errors, path, "type",
                 _t("tools2.val.type", path=path,
                    expected="/".join(_s(t) for t in typ), actual=_json_type(value)))
            return
    elif isinstance(typ, str) and not _type_matches(value, typ):
        _err(errors, path, "type",
             _t("tools2.val.type", path=path, expected=typ, actual=_json_type(value)))
        return
    allowed = schema.get("enum")
    if isinstance(allowed, list) and value not in allowed:
        shown = ", ".join(_s(x) for x in allowed)
        _err(errors, path, "enum", _t("tools2.val.enum", path=path, allowed=shown))
    num = _as_number(value)
    minimum = _bound(schema, "minimum")
    if num is not None and minimum is not None and num < minimum:
        _err(errors, path, "minimum", _t("tools2.val.minimum", path=path, limit=minimum))
    maximum = _bound(schema, "maximum")
    if num is not None and maximum is not None and num > maximum:
        _err(errors, path, "maximum", _t("tools2.val.maximum", path=path, limit=maximum))
    if isinstance(value, str):
        min_len = _bound(schema, "minLength")
        if min_len is not None and len(value) < min_len:
            _err(errors, path, "min_length",
                 _t("tools2.val.min_length", path=path, limit=min_len))
        max_len = _bound(schema, "maxLength")
        if max_len is not None and len(value) > max_len:
            _err(errors, path, "max_length",
                 _t("tools2.val.max_length", path=path, limit=max_len))
        pattern = schema.get("pattern")
        if isinstance(pattern, str) and pattern:
            try:
                if re.search(pattern, value) is None:
                    _err(errors, path, "pattern",
                         _t("tools2.val.pattern", path=path, pattern=pattern))
            except re.error:
                # schema 自己写坏了不该让校验器崩：放过该条，其余照常收集。
                pass
    if isinstance(value, dict):
        _check_object(value, schema, path, errors, depth)
    items = schema.get("items")
    if isinstance(value, (list, tuple)) and isinstance(items, dict):
        for index, item in enumerate(value):
            _check_value(item, items, "%s[%d]" % (path, index), errors, depth + 1)


def validate_args(schema, args):
    """返回全量错误列表；空列表代表通过。"""
    errors = []
    if isinstance(schema, dict):
        _check_value(args, schema, "$", errors)
    return errors


def _json_response(ref, desc_key):
    return {
        "description": _t(desc_key),
        "content": {"application/json": {"schema": ref}},
    }


def _op_list():
    return {
        "tags": [_t("tools2.openapi.tag")],
        "operationId": "toolsV2List",
        "summary": _t("tools2.route.list.summary"),
        "parameters": [
            {"name": "scope", "in": "query", "required": False,
             "schema": {"type": "string", "enum": ["all", "active"], "default": "all"},
             "description": _t("tools2.param.scope.desc")},
            {"name": "q", "in": "query", "required": False,
             "schema": {"type": "string"},
             "description": _t("tools2.param.q.desc")},
        ],
        "responses": {
            "200": _json_response({"$ref": "#/components/schemas/ToolListResponse"},
                                  "tools2.resp.ok"),
            "400": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.bad_request"),
            "500": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.server_error"),
        },
    }


def _op_detail():
    return {
        "tags": [_t("tools2.openapi.tag")],
        "operationId": "toolsV2Detail",
        "summary": _t("tools2.route.detail.summary"),
        "parameters": [
            {"name": "name", "in": "query", "required": True,
             "schema": {"type": "string"},
             "description": _t("tools2.param.name.desc")},
        ],
        "responses": {
            "200": _json_response({"$ref": "#/components/schemas/ToolDetailResponse"},
                                  "tools2.resp.ok"),
            "400": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.bad_request"),
            "404": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.not_found"),
        },
    }


def _op_validate():
    return {
        "tags": [_t("tools2.openapi.tag")],
        "operationId": "toolsV2Validate",
        "summary": _t("tools2.route.validate.summary"),
        "requestBody": {
            "required": True,
            "description": _t("tools2.body.payload.desc"),
            "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/ToolCallRequest"}}},
        },
        "responses": {
            "200": _json_response({"$ref": "#/components/schemas/ValidationResult"},
                                  "tools2.resp.ok"),
            "400": _json_response({"$ref": "#/components/schemas/ValidationResult"},
                                  "tools2.resp.bad_request"),
            "404": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.not_found"),
        },
    }


def _op_call():
    return {
        "tags": [_t("tools2.openapi.tag")],
        "operationId": "toolsV2Call",
        "summary": _t("tools2.route.call.summary"),
        "requestBody": {
            "required": True,
            "description": _t("tools2.body.payload.desc"),
            "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/ToolCallRequest"}}},
        },
        "responses": {
            "200": _json_response({"$ref": "#/components/schemas/ToolCallResult"},
                                  "tools2.resp.ok"),
            "400": _json_response({"$ref": "#/components/schemas/ValidationResult"},
                                  "tools2.resp.bad_request"),
            "404": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.not_found"),
            "500": _json_response({"$ref": "#/components/schemas/ErrorResponse"},
                                  "tools2.resp.server_error"),
        },
    }


def _openapi_paths():
    return {
        ROUTE_LIST: {"get": _op_list()},
        ROUTE_DETAIL: {"get": _op_detail()},
        ROUTE_VALIDATE: {"post": _op_validate()},
        ROUTE_CALL: {"post": _op_call()},
    }


def _schema_issue():
    return {
        "type": "object",
        "required": ["path", "message"],
        "properties": {
            "path": {"type": "string", "description": _t("tools2.schema.issue.path.desc")},
            "message": {"type": "string"},
            "code": {"type": "string",
                     "enum": ["type", "required", "enum", "minimum", "maximum",
                              "min_length", "max_length", "pattern", "additional",
                              "unknown_tool"]},
        },
    }


def _schema_tool_summary():
    return {
        "type": "object",
        "required": ["name", "title", "description", "parameter_count",
                     "required", "source", "core", "aliases"],
        "properties": {
            "name": {"type": "string"},
            "title": {"type": "string"},
            "description": {"type": "string"},
            "parameter_count": {"type": "integer"},
            "required": {"type": "array", "items": {"type": "string"}},
            "source": {"type": "string", "enum": ["registry", "signature"]},
            "core": {"type": "boolean"},
            "aliases": {"type": "array", "items": {"type": "string"}},
        },
    }


def _schema_error():
    return {
        "type": "object",
        "required": ["error"],
        "properties": {
            "ok": {"type": "boolean", "default": False},
            "error": {"type": "string"},
            "tool": {"type": "string"},
            "errors": {"type": "array", "items": {"$ref": "#/components/schemas/ValidationIssue"}},
            "error_count": {"type": "integer"},
        },
    }


def _schemas_tool_io():
    return {
        "ToolListResponse": {
            "type": "object",
            "required": ["ok", "scope", "count", "tools"],
            "properties": {
                "ok": {"type": "boolean"},
                "scope": {"type": "string", "enum": ["all", "active"]},
                "count": {"type": "integer"},
                "tools": {"type": "array", "items": {"$ref": "#/components/schemas/ToolSummary"}},
            },
        },
        "ToolDetailResponse": {
            "type": "object",
            "required": ["ok", "tool"],
            "properties": {
                "ok": {"type": "boolean"},
                "tool": {
                    "type": "object",
                    "required": ["name", "resolved_name", "parameters", "call_schema"],
                    "properties": {
                        "name": {"type": "string"},
                        "resolved_name": {"type": "string"},
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "source": {"type": "string", "enum": ["registry", "signature"]},
                        "core": {"type": "boolean"},
                        "aliases": {"type": "array", "items": {"type": "string"}},
                        "parameters": {"type": "object"},
                        "call_schema": {"type": "object"},
                    },
                },
            },
        },
    }


def _schemas_call():
    return {
        "ValidationResult": {
            "type": "object",
            "required": ["ok", "errors", "error_count"],
            "properties": {
                "ok": {"type": "boolean"},
                "tool": {"type": "string"},
                "resolved_name": {"type": "string"},
                "errors": {"type": "array", "items": {"$ref": "#/components/schemas/ValidationIssue"}},
                "error_count": {"type": "integer"},
                "error": {"type": "string"},
            },
        },
        "ToolCallRequest": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string"},
                "args": {"type": "object",
                         "description": _t("tools2.schema.toolcall.args.desc")},
            },
        },
        "ToolCallResult": {
            "type": "object",
            "required": ["ok", "tool", "result", "elapsed_ms"],
            "properties": {
                "ok": {"type": "boolean"},
                "tool": {"type": "string"},
                "resolved_name": {"type": "string"},
                "result": {"type": "string"},
                "elapsed_ms": {"type": "integer"},
                "errors": {"type": "array", "items": {"$ref": "#/components/schemas/ValidationIssue"}},
                "error_count": {"type": "integer"},
            },
        },
    }


def _openapi_components():
    schemas = {
        "ValidationIssue": _schema_issue(),
        "ToolSummary": _schema_tool_summary(),
        "ErrorResponse": _schema_error(),
    }
    schemas.update(_schemas_tool_io())
    schemas.update(_schemas_call())
    return {"schemas": schemas}


def export_openapi_fragment():
    """导出四条路由的 OpenAPI 片段（可直接合进宿主 spec）。"""
    return {
        "openapi": OPENAPI_VERSION,
        "info": {
            "title": _t("tools2.openapi.title"),
            "version": API_VERSION,
            "description": _t("tools2.openapi.description"),
        },
        "tags": [{
            "name": _t("tools2.openapi.tag"),
            "description": _t("tools2.openapi.description"),
        }],
        "paths": _openapi_paths(),
        "components": _openapi_components(),
    }


#: 接线清单：(方法, 路径, 处理函数)。路由表与文档都从这里取，避免三处各写一份。
ROUTES = (
    ("GET", ROUTE_LIST, list_tools),
    ("GET", ROUTE_DETAIL, tool_detail),
    ("POST", ROUTE_VALIDATE, validate_tool),
    ("POST", ROUTE_CALL, call_tool),
)

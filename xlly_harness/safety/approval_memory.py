# -*- coding: utf-8 -*-
"""审批记忆与批量审批（R136.84 / T614–T618 / AC136.84.1–.8）。

问题
----
HITL 审批是「一次一问」：同一个工具的同一类操作，第二次、第三次仍然要弹窗。
这既是「全自动其实不自动」的体感来源，也是无人值守任务反复超时失败的原因。
但放宽审批是安全敏感的，所以本模块**只放宽可解释、可追溯、可失效的那一部分**。

三条硬边界（不可配置、不可绕过）
--------------------------------
1. **critical 永不记忆**：每次都要问。即便调用方显式把 ``max_risk`` 配成
   ``critical``，记忆上限也会被压回 ``dangerous``。
2. **未登记工具永不记忆**：判定复用 ``classifier.is_registered``（TOOL_RISK /
   READONLY_TOOLS 两份显式登记），没登记的一律每次问。
3. **批量接口不构成旁路**：``apply_batch(choice="allow_all")`` 对上述两类条目
   只会返回 ``deferred``，不会放行；只有 ``per_item`` 里**逐条显式点 True**
   才算人工批准，且仍然不写入记忆。

记忆粒度
--------
``同会话 × 同工具 × 参数特征摘要一致 × 风险等级 ≤ 上限``。摘要是对
``{"tool": ..., "args": {...}}`` 做规范化 JSON（键排序、无空格）后取 SHA-256，
因此路径从 ``/tmp/a`` 变成 ``/etc/passwd`` 会得到完全不同的摘要，必须重新询问。

作用域与过期
------------
- 记忆挂在会话对象上，``end_session()`` / ``close()`` 立即清空；
- 可选 ``ttl``（秒）：超过后单条记忆自动失效（默认 0 = 只在会话存活期内有效）；
- 读写全程 ``threading.RLock``，多线程下不会读到半截状态。

超时
----
``handle_choice(..., choice="timeout")`` 一律按**拒绝**处理（fail-closed），
并在返回值里说明：任务停在哪、该操作有没有执行、能不能续跑。

留痕
----
每次放行 / 拒绝（显式拒绝会撤销同名记忆）/ 延迟 / 记忆写入都追加一条 JSON 到
``<XLLY_DATA>/approval_memory.log``，字段含 ``ts / event / session / tool /
digest / risk / basis / approver``，可用 ``records()`` 按工具 / 事件 / 会话查询。

零第三方依赖；不含任何按操作系统分叉的代码，四端同一套实现。

i18n
----
本模块所有面向用户的文案都走 ``_t(key)`` 取本地多语种表（10 个预设语种齐全）。
语种 key 与译文同时登记在
``2026-11-09/approval-memory/outputs/I18N-KEYS.md``，待 ``i18n.py`` 解冻后
可无损迁入 ``xlly_harness/i18n_data/``；与 ``i18n.py`` 同名 key 冲突时以本表为准。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time

# ── 常量 ────────────────────────────────────────────────────
#: 与 safety/classifier.py 的 LEVELS 同序；这里独立抄一份，避免导入顺序依赖。
RISK_ORDER = ("safe", "caution", "dangerous", "critical")
_RED_LINE = "critical"
DEFAULT_MAX_RISK = "caution"
DEFAULT_BATCH_LIMIT = 8
DEFAULT_CONFIRM_TIMEOUT = 120
_MAX_BATCH_LIMIT = 100
_MAX_AUDIT_BYTES = 2 * 1024 * 1024

#: 多语言文案（与 i18n.py 的 LANGS 一致；key 规范见模块 docstring）。
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

_MESSAGES = {
    "safety.approval_memory.remembered": {
        "zh": "本会话已允许过同一操作（参数特征一致），不再询问",
        "en": "Already allowed in this session with the same argument signature; not asking again",
        "ja": "このセッションで同一操作（引数シグネチャ一致）を許可済みのため、再確認しません",
        "ko": "이 세션에서 동일한 작업(인자 시그니처 동일)을 이미 허용했으므로 다시 묻지 않습니다",
        "es": "Ya se permitió esta operación en la sesión con la misma firma de argumentos; no se vuelve a preguntar",
        "fr": "Cette opération a déjà été autorisée dans la session avec la même signature d'arguments ; pas de nouvelle demande",
        "de": "Diese Operation wurde in dieser Sitzung mit identischer Argument-Signatur bereits erlaubt; keine erneute Abfrage",
        "ru": "Эта операция уже разрешена в этой сессии с той же сигнатурой аргументов; повторно не спрашиваем",
        "pt": "Esta operação já foi permitida na sessão com a mesma assinatura de argumentos; não perguntar novamente",
        "zh-TW": "本工作階段已允許過同一操作（參數特徵一致），不再詢問",
    },
    "safety.approval_memory.first_time": {
        "zh": "首次出现的操作，需要人工确认",
        "en": "First occurrence of this operation; human confirmation required",
        "ja": "この操作は初回のため、人による確認が必要です",
        "ko": "이 작업은 처음 발생했으므로 사람의 확인이 필요합니다",
        "es": "Primera aparición de esta operación; se requiere confirmación humana",
        "fr": "Première occurrence de cette opération ; une confirmation humaine est requise",
        "de": "Erstes Auftreten dieser Operation; menschliche Bestätigung erforderlich",
        "ru": "Первое появление этой операции; требуется подтверждение человека",
        "pt": "Primeira ocorrência desta operação; confirmação humana necessária",
        "zh-TW": "首次出現的操作，需要人工確認",
    },
    "safety.approval_memory.args_changed": {
        "zh": "参数特征与记忆不同，需要重新确认",
        "en": "Argument signature differs from memory; confirmation required again",
        "ja": "引数シグネチャが記憶と異なるため、再確認が必要です",
        "ko": "인자 시그니처가 기억과 달라 다시 확인해야 합니다",
        "es": "La firma de argumentos difiere de la memoria; se requiere confirmación de nuevo",
        "fr": "La signature des arguments diffère de la mémoire ; nouvelle confirmation requise",
        "de": "Die Argument-Signatur weicht vom Gedächtnis ab; erneute Bestätigung erforderlich",
        "ru": "Сигнатура аргументов отличается от запомненной; требуется повторное подтверждение",
        "pt": "A assinatura de argumentos difere da memória; confirmação necessária novamente",
        "zh-TW": "參數特徵與記憶不同，需要重新確認",
    },
    "safety.approval_memory.red_line_critical": {
        "zh": "风险等级为 critical：永不记忆，每次都要人工确认",
        "en": "Risk level is critical: never remembered, always ask a human",
        "ja": "リスクが critical のため記憶しません。毎回人による確認が必要です",
        "ko": "위험도가 critical이므로 기억하지 않습니다. 매번 사람이 확인해야 합니다",
        "es": "El riesgo es critical: nunca se memoriza, siempre se pregunta a una persona",
        "fr": "Risque critical : jamais mémorisé, toujours demander à un humain",
        "de": "Risikostufe critical: wird nie gemerkt, immer einen Menschen fragen",
        "ru": "Уровень риска critical: никогда не запоминается, всегда спрашивать человека",
        "pt": "Nível de risco critical: nunca é memorizado, sempre perguntar a um humano",
        "zh-TW": "風險等級為 critical：永不記憶，每次都要人工確認",
    },
    "safety.approval_memory.red_line_unregistered": {
        "zh": "工具未登记风险等级：永不记忆，每次都要人工确认",
        "en": "Tool has no registered risk level: never remembered, always ask a human",
        "ja": "ツールのリスクが未登録のため記憶しません。毎回人による確認が必要です",
        "ko": "도구의 위험도가 등록되지 않아 기억하지 않습니다. 매번 사람이 확인해야 합니다",
        "es": "La herramienta no tiene nivel de riesgo registrado: nunca se memoriza, siempre se pregunta",
        "fr": "Outil sans niveau de risque enregistré : jamais mémorisé, toujours demander",
        "de": "Werkzeug ohne registrierte Risikostufe: wird nie gemerkt, immer fragen",
        "ru": "У инструмента не зарегистрирован уровень риска: никогда не запоминается, всегда спрашивать",
        "pt": "Ferramenta sem nível de risco registrado: nunca é memorizada, sempre perguntar",
        "zh-TW": "工具未登錄風險等級：永不記憶，每次都要人工確認",
    },
    "safety.approval_memory.over_cap": {
        "zh": "风险等级 {risk} 超过记忆上限 {cap}，需要人工确认",
        "en": "Risk {risk} exceeds the memory cap {cap}; human confirmation required",
        "ja": "リスク {risk} が記憶上限 {cap} を超えているため、人による確認が必要です",
        "ko": "위험도 {risk}가 기억 상한 {cap}을 초과하여 사람의 확인이 필요합니다",
        "es": "El riesgo {risk} supera el límite de memoria {cap}; se requiere confirmación humana",
        "fr": "Le risque {risk} dépasse la limite de mémoire {cap} ; confirmation humaine requise",
        "de": "Risiko {risk} überschreitet die Gedächtnisgrenze {cap}; menschliche Bestätigung erforderlich",
        "ru": "Риск {risk} превышает предел памяти {cap}; требуется подтверждение человека",
        "pt": "O risco {risk} excede o limite de memória {cap}; confirmação humana necessária",
        "zh-TW": "風險等級 {risk} 超過記憶上限 {cap}，需要人工確認",
    },
    "safety.approval_memory.session_closed": {
        "zh": "会话已结束，审批记忆已失效，需要重新确认",
        "en": "Session has ended; approval memory is invalid, please confirm again",
        "ja": "セッションが終了したため承認記憶は無効です。再確認してください",
        "ko": "세션이 종료되어 승인 기억이 무효입니다. 다시 확인해 주세요",
        "es": "La sesión terminó; la memoria de aprobación no es válida, confirme de nuevo",
        "fr": "La session est terminée ; la mémoire d'approbation est invalide, veuillez confirmer",
        "de": "Sitzung beendet; Genehmigungsgedächtnis ist ungültig, bitte erneut bestätigen",
        "ru": "Сессия завершена; память одобрений недействительна, подтвердите заново",
        "pt": "A sessão terminou; a memória de aprovação é inválida, confirme novamente",
        "zh-TW": "工作階段已結束，審批記憶已失效，需要重新確認",
    },
    "safety.approval_memory.no_session": {
        "zh": "没有会话标识，审批记忆不可用，需要人工确认",
        "en": "No session identifier; approval memory unavailable, human confirmation required",
        "ja": "セッション識別子がないため承認記憶は利用できません。人による確認が必要です",
        "ko": "세션 식별자가 없어 승인 기억을 사용할 수 없습니다. 사람의 확인이 필요합니다",
        "es": "Sin identificador de sesión; la memoria de aprobación no está disponible, confirme",
        "fr": "Aucun identifiant de session ; mémoire d'approbation indisponible, confirmez",
        "de": "Keine Sitzungskennung; Genehmigungsgedächtnis nicht verfügbar, bitte bestätigen",
        "ru": "Нет идентификатора сессии; память одобрений недоступна, подтвердите вручную",
        "pt": "Sem identificador de sessão; memória de aprovação indisponível, confirme",
        "zh-TW": "沒有工作階段識別碼，審批記憶不可用，需要人工確認",
    },
    "safety.approval_memory.disabled": {
        "zh": "审批记忆未启用，需要人工确认",
        "en": "Approval memory is disabled; human confirmation required",
        "ja": "承認記憶が無効のため、人による確認が必要です",
        "ko": "승인 기억이 비활성화되어 사람의 확인이 필요합니다",
        "es": "La memoria de aprobación está deshabilitada; se requiere confirmación humana",
        "fr": "La mémoire d'approbation est désactivée ; confirmation humaine requise",
        "de": "Genehmigungsgedächtnis ist deaktiviert; menschliche Bestätigung erforderlich",
        "ru": "Память одобрений отключена; требуется подтверждение человека",
        "pt": "A memória de aprovação está desativada; confirmação humana necessária",
        "zh-TW": "審批記憶未啟用，需要人工確認",
    },
    "safety.approval_memory.timeout": {
        "zh": "等待 {seconds}s 无响应，按拒绝处理（fail-closed）",
        "en": "No response within {seconds}s; treated as denial (fail-closed)",
        "ja": "{seconds} 秒応答がないため拒否として扱います（fail-closed）",
        "ko": "{seconds}초 동안 응답이 없어 거부로 처리합니다(fail-closed)",
        "es": "Sin respuesta en {seconds}s; se trata como rechazo (fail-closed)",
        "fr": "Aucune réponse après {seconds}s ; traité comme un refus (fail-closed)",
        "de": "Keine Antwort innerhalb von {seconds}s; wird als Ablehnung gewertet (fail-closed)",
        "ru": "Нет ответа за {seconds}с; считается отказом (fail-closed)",
        "pt": "Sem resposta em {seconds}s; tratado como recusa (fail-closed)",
        "zh-TW": "等待 {seconds}s 無回應，按拒絕處理（fail-closed）",
    },
    "safety.approval_memory.timeout_state": {
        "zh": "任务停在这一步之前，该操作未执行；补齐确认后可以续跑",
        "en": "The task is paused before this step and the operation was not executed; it can resume after confirmation",
        "ja": "タスクはこの手順の直前で停止し、操作は実行されていません。確認後に再開できます",
        "ko": "작업은 이 단계 직전에서 멈췄고 해당 조작은 실행되지 않았습니다. 확인 후 재개할 수 있습니다",
        "es": "La tarea está en pausa antes de este paso y la operación no se ejecutó; puede reanudarse tras confirmar",
        "fr": "La tâche est en pause avant cette étape et l'opération n'a pas été exécutée ; elle peut reprendre après confirmation",
        "de": "Die Aufgabe ist vor diesem Schritt angehalten und die Operation wurde nicht ausgeführt; nach Bestätigung fortsetzbar",
        "ru": "Задача приостановлена перед этим шагом, операция не выполнена; после подтверждения можно продолжить",
        "pt": "A tarefa está pausada antes deste passo e a operação não foi executada; pode retomar após confirmação",
        "zh-TW": "任務停在這一步之前，該操作未執行；補齊確認後可以續跑",
    },
    "safety.approval_memory.no_answer": {
        "zh": "未收到明确回答（空回答 / 取消 / 无法识别），按拒绝处理；该操作未执行，重新提问并明确回答后可以续跑",
        "en": "No explicit answer received (empty / cancelled / unrecognized); treated as denial. The operation was not executed and can resume after an explicit answer",
        "ja": "明確な回答がないため（空・キャンセル・判別不能）拒否として扱います。操作は実行されておらず、再質問に明確に回答すれば再開できます",
        "ko": "명확한 응답이 없어(빈 응답/취소/식별 불가) 거부로 처리합니다. 해당 조작은 실행되지 않았고, 다시 질문하고 명확히 답하면 재개할 수 있습니다",
        "es": "No se recibió una respuesta explícita (vacía, cancelada o no reconocida); se trata como rechazo. La operación no se ejecutó y puede reanudarse tras responder de forma explícita", "fr": "Aucune réponse explicite reçue (vide, annulée ou non reconnue) ; traité comme un refus. L'opération n'a pas été exécutée et peut reprendre après une réponse explicite",
        "de": "Keine eindeutige Antwort erhalten (leer, abgebrochen oder unbekannt); wird als Ablehnung gewertet. Die Operation wurde nicht ausgeführt und ist nach eindeutiger Antwort fortsetzbar", "ru": "Явного ответа не получено (пусто, отменено или не распознано); считается отказом. Операция не выполнена; можно продолжить после явного ответа",
        "pt": "Nenhuma resposta explícita foi recebida (vazia, cancelada ou não reconhecida); tratado como recusa. A operação não foi executada e pode retomar após uma resposta explícita", "zh-TW": "沒有收到明確回答（空回答／取消／無法辨識），按拒絕處理；該操作未執行，重新提問並明確回答後可以續跑"},
    "safety.approval_memory.denied": {
        "zh": "已拒绝",
        "en": "Denied",
        "ja": "拒否しました",
        "ko": "거부되었습니다",
        "es": "Rechazado",
        "fr": "Refusé",
        "de": "Abgelehnt",
        "ru": "Отклонено",
        "pt": "Recusado",
        "zh-TW": "已拒絕",
    },
    "safety.approval_memory.approver_human": {
        "zh": "人工批准",
        "en": "Approved by human",
        "ja": "人による承認",
        "ko": "사람이 승인",
        "es": "Aprobado por una persona",
        "fr": "Approuvé par un humain",
        "de": "Von Mensch genehmigt",
        "ru": "Одобрено человеком",
        "pt": "Aprovado por humano",
        "zh-TW": "人工批准",
    },
    "safety.approval_memory.approver_memory": {
        "zh": "会话记忆自动放行",
        "en": "Auto-allowed by session memory",
        "ja": "セッション記憶により自動許可",
        "ko": "세션 기억으로 자동 허용",
        "es": "Permitido automáticamente por la memoria de sesión",
        "fr": "Autorisé automatiquement par la mémoire de session",
        "de": "Automatisch durch Sitzungsgedächtnis erlaubt",
        "ru": "Автоматически разрешено памятью сессии",
        "pt": "Permitido automaticamente pela memória da sessão",
        "zh-TW": "工作階段記憶自動放行",
    },
    "safety.approval_memory.batch_empty": {
        "zh": "待审批队列为空",
        "en": "Approval queue is empty",
        "ja": "承認待ちキューは空です",
        "ko": "승인 대기 큐가 비어 있습니다",
        "es": "La cola de aprobación está vacía",
        "fr": "La file d'approbation est vide",
        "de": "Die Genehmigungswarteschlange ist leer",
        "ru": "Очередь одобрений пуста",
        "pt": "A fila de aprovação está vazia",
        "zh-TW": "待審批隊列為空",
    },
    "safety.approval_memory.batch_truncated": {
        "zh": "本次最多列出 {limit} 条，剩余 {rest} 条仍在队列",
        "en": "At most {limit} items are listed this time; {rest} remain queued",
        "ja": "今回は最大 {limit} 件を表示します。残り {rest} 件はキューに残っています",
        "ko": "이번에는 최대 {limit}개만 표시합니다. 나머지 {rest}개는 큐에 남아 있습니다",
        "es": "Esta vez se listan como máximo {limit} elementos; quedan {rest} en cola",
        "fr": "Au plus {limit} éléments sont listés cette fois ; {rest} restent en file",
        "de": "Diesmal werden höchstens {limit} Einträge gelistet; {rest} bleiben in der Warteschlange",
        "ru": "Показано не более {limit} элементов; ещё {rest} остаются в очереди",
        "pt": "No máximo {limit} itens são listados; {rest} permanecem na fila",
        "zh-TW": "本次最多列出 {limit} 條，剩餘 {rest} 條仍在隊列",
    },
    "safety.approval_memory.batch_red_line_deferred": {
        "zh": "强制人工红线：批量「全部允许」不会放行该条",
        "en": "Human-only red line: batch \"allow all\" will not approve this item",
        "ja": "強制人的レッドライン：一括「すべて許可」でもこの項目は許可されません",
        "ko": "강제 사람 전용 레드라인: 일괄 '모두 허용'으로도 이 항목은 승인되지 않습니다",
        "es": "Línea roja solo humana: \"permitir todo\" en lote no aprobará este elemento",
        "fr": "Ligne rouge réservée à l'humain : « tout autoriser » en lot n'approuvera pas cet élément",
        "de": "Nur-menschliche rote Linie: \"Alle erlauben\" im Stapel gibt diesen Eintrag nicht frei",
        "ru": "Красная линия только для человека: пакетное «разрешить всё» не одобрит этот пункт",
        "pt": "Linha vermelha exclusiva humana: \"permitir tudo\" em lote não aprovará este item",
        "zh-TW": "強制人工紅線：批次「全部允許」不會放行該條",
    },
    "safety.approval_memory.batch_per_item_default_deny": {
        "zh": "未明确指定逐条选择的条目按拒绝处理（fail-closed）",
        "en": "Items without an explicit per-item choice are denied (fail-closed)",
        "ja": "個別選択が明示されていない項目は拒否します（fail-closed）",
        "ko": "항목별 선택이 명시되지 않은 항목은 거부합니다(fail-closed)",
        "es": "Los elementos sin elección explícita por elemento se rechazan (fail-closed)",
        "fr": "Les éléments sans choix explicite sont refusés (fail-closed)",
        "de": "Einträge ohne explizite Einzelauswahl werden abgelehnt (fail-closed)",
        "ru": "Пункты без явного выбора по отдельности отклоняются (fail-closed)",
        "pt": "Itens sem escolha explícita por item são recusados (fail-closed)",
        "zh-TW": "未明確指定逐條選擇的條目按拒絕處理（fail-closed）",
    },
    "safety.approval_memory.batch_memory_hit": {
        "zh": "命中本会话记忆，批量审批直接放行",
        "en": "Matches session memory; allowed directly in batch approval",
        "ja": "セッション記憶に一致するため、一括承認で直接許可します",
        "ko": "세션 기억과 일치하여 일괄 승인에서 바로 허용합니다",
        "es": "Coincide con la memoria de sesión; se permite directamente en la aprobación por lotes",
        "fr": "Correspond à la mémoire de session ; autorisé directement en approbation par lot",
        "de": "Entspricht dem Sitzungsgedächtnis; wird in der Stapelgenehmigung direkt erlaubt",
        "ru": "Совпадает с памятью сессии; разрешено напрямую при пакетном одобрении",
        "pt": "Corresponde à memória da sessão; permitido diretamente na aprovação em lote",
        "zh-TW": "命中本工作階段記憶，批次審批直接放行",
    },
    "safety.approval_memory.remember_refused": {
        "zh": "不满足记忆条件，已拒绝写入：{why}",
        "en": "Does not meet memory criteria; refused to store: {why}",
        "ja": "記憶条件を満たさないため保存を拒否しました：{why}",
        "ko": "기억 조건을 충족하지 않아 저장을 거부했습니다: {why}",
        "es": "No cumple los criterios de memoria; se rechazó guardar: {why}",
        "fr": "Ne remplit pas les critères de mémoire ; enregistrement refusé : {why}",
        "de": "Erfüllt die Gedächtniskriterien nicht; Speichern abgelehnt: {why}",
        "ru": "Не соответствует критериям памяти; сохранение отклонено: {why}",
        "pt": "Não atende aos critérios de memória; gravação recusada: {why}",
        "zh-TW": "不滿足記憶條件，已拒絕寫入：{why}",
    },
}

_AUDIT_LOCK = threading.Lock()
_REGISTRY = {}
_REGISTRY_LOCK = threading.RLock()


# ── i18n ────────────────────────────────────────────────────

def _i18n_keys():
    """本模块使用的全部 i18n key（供 I18N-KEYS.md / 迁移脚本核对）。"""
    return tuple(sorted(_MESSAGES))


def _missing_translations():
    """返回 {key: [缺失语种]}；空 dict 表示 10 个预设语种全部齐全。"""
    out = {}
    for key, item in _MESSAGES.items():
        miss = [lang for lang in LANGS if not str(item.get(lang) or "").strip()]
        if miss:
            out[key] = miss
    return out


def _t(key, **kw):
    """取文案：优先跟随当前界面语言，缺语种回落 zh，再缺回落 key。"""
    item = _MESSAGES.get(key) or {}
    lang = "zh"
    try:
        from ..i18n import current as _current
        lang = _current() or "zh"
    except Exception:                                       # noqa: BLE001
        lang = "zh"
    text = item.get(lang) or item.get("zh") or key
    if kw:
        try:
            return text.format(**kw)
        except Exception:                                   # noqa: BLE001
            return text
    return text


# ── 配置 ────────────────────────────────────────────────────

def _coerce_bool(v, fallback):
    if isinstance(v, bool):
        return v
    if v is None:
        return fallback
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on", "是", "开", "开启"):
        return True
    if s in ("0", "false", "no", "n", "off", "否", "关", "关闭"):
        return False
    return fallback


def _coerce_int(v, fallback, lo=0, hi=None):
    try:
        n = int(str(v).strip())
    except Exception:                                       # noqa: BLE001
        return fallback
    if n < lo:
        return fallback
    if hi is not None and n > hi:
        return hi
    return n


def _config():
    """读审批记忆配置。任何异常都回退默认值（记忆功能本身可选，不阻断主流程）。

    由于本轮 ``config.py`` 不在可改范围内，配置来源按以下优先级：
      1. ``config.APPROVAL_MEMORY``（dict，未来由配置层提供）
      2. 环境变量 ``XLLY_APPROVAL_MEMORY_MAX_RISK`` /
         ``XLLY_APPROVAL_MEMORY_BATCH_LIMIT`` / ``XLLY_APPROVAL_MEMORY_TTL``
      3. 模块默认值（``max_risk=caution`` / ``batch_limit=8`` / ``ttl=0``）
    """
    out = {
        "enabled": True,
        "max_risk": DEFAULT_MAX_RISK,
        "batch_limit": DEFAULT_BATCH_LIMIT,
        "ttl_seconds": 0,
        "audit": True,
    }
    raw = None
    try:
        from .. import config as _cfg
        raw = getattr(_cfg, "APPROVAL_MEMORY", None)
    except Exception:                                       # noqa: BLE001
        raw = None
    if isinstance(raw, dict):
        if "enabled" in raw:
            out["enabled"] = _coerce_bool(raw.get("enabled"), out["enabled"])
        if "audit" in raw:
            out["audit"] = _coerce_bool(raw.get("audit"), out["audit"])
        if raw.get("max_risk") is not None:
            out["max_risk"] = str(raw.get("max_risk"))
        if raw.get("batch_limit") is not None:
            out["batch_limit"] = _coerce_int(raw.get("batch_limit"),
                                             DEFAULT_BATCH_LIMIT, 1,
                                             _MAX_BATCH_LIMIT)
        if raw.get("ttl_seconds") is not None:
            out["ttl_seconds"] = _coerce_int(raw.get("ttl_seconds"), 0, 0)

    env = os.environ
    if env.get("XLLY_APPROVAL_MEMORY_MAX_RISK"):
        out["max_risk"] = env["XLLY_APPROVAL_MEMORY_MAX_RISK"].strip()
    if env.get("XLLY_APPROVAL_MEMORY_BATCH_LIMIT"):
        out["batch_limit"] = _coerce_int(env["XLLY_APPROVAL_MEMORY_BATCH_LIMIT"],
                                         out["batch_limit"], 1, _MAX_BATCH_LIMIT)
    if env.get("XLLY_APPROVAL_MEMORY_TTL"):
        out["ttl_seconds"] = _coerce_int(env["XLLY_APPROVAL_MEMORY_TTL"],
                                         out["ttl_seconds"], 0)
    return out


def _norm_risk(value):
    s = str(value or "").strip().lower()
    return s if s in RISK_ORDER else ""


def _effective_cap(max_risk=None):
    """记忆可覆盖的风险上限。

    **critical 永不记忆**：即便调用方把上限写成 ``critical``，也会被压回
    ``dangerous``。认不出的值一律退回 ``caution``（保守），不静默放宽。
    """
    raw = max_risk
    if raw is None:
        raw = _config().get("max_risk")
    r = _norm_risk(raw) or DEFAULT_MAX_RISK
    return "dangerous" if r == _RED_LINE else r


# ── 参数摘要 ────────────────────────────────────────────────

def _json_default(o):
    if isinstance(o, (bytes, bytearray)):
        return "bytes:%d:%s" % (len(o),
                                hashlib.sha256(bytes(o)).hexdigest()[:16])
    return "%s:%r" % (type(o).__name__, o)


def _canonical(value):
    """稳定序列化：键排序 + 无空格；不可序列化对象退化为类型+repr。"""
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), default=_json_default)
    except Exception:                                       # noqa: BLE001
        try:
            items = sorted((str(k), repr(v))
                           for k, v in dict(value or {}).items())
            return repr(items)
        except Exception:                                   # noqa: BLE001
            return repr(value)


def _digest(tool, args=None):
    """同会话 / 同工具 / 同参数特征 → 同一摘要（sha256 十六进制全串）。"""
    blob = "%s|%s" % (str(tool or ""), _canonical(args or {}))
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _brief_args(args=None, limit=160):
    """给留痕用的短摘要（脱敏后截断），不含完整文件内容。"""
    s = _canonical(args or {})
    try:
        from ..logger import redact as _redact
        s = _redact(s)
    except Exception:                                       # noqa: BLE001
        pass
    return s if len(s) <= limit else s[:limit] + "…"


# ── 风险与登记（只读复用既有口径）──────────────────────────

def _is_registered(tool):
    """是否在 classifier 的显式登记表里（TOOL_RISK / READONLY_TOOLS）。

    判定失败按**未登记**处理（fail-closed），宁可多问一次。
    """
    try:
        from .classifier import is_registered as _registered
        return bool(_registered(tool))
    except Exception:                                       # noqa: BLE001
        return False


def _resolve_risk(tool, args=None, risk=None):
    """确定风险等级。返回 (risk, source)。

    - 调用方显式给 ``risk`` 时以其为准（便于测试与上游复用分类结果）；
    - 否则调用 ``classifier.classify``；
    - 分类器异常 → ``critical``（fail-closed），而不是 safe。
    """
    explicit = _norm_risk(risk)
    if explicit:
        return explicit, "caller"
    try:
        from .classifier import classify as _classify
        got = _norm_risk(_classify(tool, args or {})[0])
        if got:
            return got, "classifier"
    except Exception:                                       # noqa: BLE001
        pass
    return _RED_LINE, "fail_closed"


def _eligibility(tool, args=None, risk=None, max_risk=None):
    """判断「这一条能不能被记忆」。

    返回 dict：``eligible / basis / reason_key / reason_params / risk / cap /
    registered``。``basis`` 为强制红线名（``red_line_*``）或 ``over_cap``。
    """
    cap = _effective_cap(max_risk)
    resolved, source = _resolve_risk(tool, args, risk)
    registered = _is_registered(tool)
    base = {"risk": resolved, "risk_source": source, "cap": cap,
            "registered": registered}
    if not registered:
        return dict(base, eligible=False, basis="red_line_unregistered",
                    reason_key="safety.approval_memory.red_line_unregistered",
                    reason_params={})
    if resolved == _RED_LINE:
        return dict(base, eligible=False, basis="red_line_critical",
                    reason_key="safety.approval_memory.red_line_critical",
                    reason_params={})
    if RISK_ORDER.index(resolved) > RISK_ORDER.index(cap):
        return dict(base, eligible=False, basis="over_cap",
                    reason_key="safety.approval_memory.over_cap",
                    reason_params={"risk": resolved, "cap": cap})
    return dict(base, eligible=True, basis="eligible", reason_key="",
                reason_params={})


# ── 留痕 ────────────────────────────────────────────────────

def _audit_path():
    """审批留痕文件路径（只允许落在便携数据根内）。

    取不到数据根时返回空串：``_write_record`` 会显式失败，而不是偷偷写到
    用户 HOME（便携盘要求所有持久文件随盘走）。
    """
    try:
        from .. import config as _cfg
        root = str(getattr(_cfg, "ROOT_DIR", "") or "")
    except Exception:                                       # noqa: BLE001
        root = ""
    if not root:
        return ""
    return os.path.join(root, "approval_memory.log")


def _write_record(rec, path=None):
    """追加一条结构化记录。返回 (ok, why)；失败必须如实返回，不假装成功。"""
    path = path or _audit_path()
    if not path:
        return False, "no_audit_path"
    try:
        line = json.dumps(rec, ensure_ascii=False, default=str)
    except Exception as e:                                  # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)
    try:
        from ..logger import redact as _redact
        line = _redact(line)
    except Exception:                                       # noqa: BLE001
        pass
    try:
        from ..utils.io import append_text as _append
        with _AUDIT_LOCK:
            try:
                if os.path.exists(path) and os.path.getsize(path) > _MAX_AUDIT_BYTES:
                    os.replace(path, path + ".1")
            except Exception:                               # noqa: BLE001
                pass
            return _append(path, line + "\n")
    except Exception as e:                                  # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)


def _records(limit=None, tool=None, event=None, session=None, path=None):
    """读留痕。可按工具 / 事件 / 会话过滤；返回按时间正序的 dict 列表。"""
    path = path or _audit_path()
    if not path:
        return []
    out = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:                           # noqa: BLE001
                    continue
                if tool is not None and rec.get("tool") != tool:
                    continue
                if event is not None and rec.get("event") != event:
                    continue
                if session is not None and rec.get("session") != session:
                    continue
                out.append(rec)
    except Exception:                                       # noqa: BLE001
        return []
    if limit is None or limit == "":
        return out
    n = 0 if limit is False else _coerce_int(limit, len(out), 0)  # 非法值=不过滤
    return out[-n:] if n > 0 else []


# ── 记忆对象 ────────────────────────────────────────────────

class ApprovalMemory:
    """一个会话一份的审批记忆。

    安全约束：
      - ``session_id`` 为空 → 永不记忆（fail-closed）；
      - ``close()`` 后所有查询都返回 confirm；
      - critical / 未登记工具永远不写入 ``_entries``（``remember`` 会拒绝）。
    """

    def __init__(self, session_id, max_risk=None, ttl=None, batch_limit=None,
                 audit_path=None, clock=None, enabled=None):
        cfg = _config()
        self.session_id = str(session_id or "")
        self.max_risk = _effective_cap(max_risk if max_risk is not None
                                       else cfg["max_risk"])
        self.ttl = _coerce_int(ttl if ttl is not None else cfg["ttl_seconds"],
                               0, 0)
        self.batch_limit = _coerce_int(batch_limit if batch_limit is not None
                                       else cfg["batch_limit"],
                                       DEFAULT_BATCH_LIMIT, 1, _MAX_BATCH_LIMIT)
        self.audit_path = audit_path or None
        self.enabled = bool(cfg["enabled"] if enabled is None else enabled)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._entries = {}
        self._closed = False

    # -- 基础 -------------------------------------------------
    @property
    def closed(self):
        return self._closed

    def _now(self):
        try:
            return float(self._clock())
        except Exception:                                   # noqa: BLE001
            return time.time()

    def _ts_text(self, epoch=None):
        return time.strftime("%Y-%m-%d %H:%M:%S",
                             time.localtime(epoch if epoch is not None
                                            else self._now()))

    def _expired(self, entry):
        if self.ttl and (self._now() - float(entry.get("created_at") or 0)) > self.ttl:
            return True
        return False

    def _purge_locked(self):
        dead = [k for k, v in self._entries.items() if self._expired(v)]
        for k in dead:
            self._entries.pop(k, None)
        return len(dead)

    def _decision(self, action, basis, key, params, tool, dg, risk, source,
                  registered, extra=None):
        d = {
            "action": action,
            "basis": basis,
            "eligible": bool(extra.get("eligible")) if extra else False,
            "tool": str(tool or ""),
            "digest": dg,
            "risk": risk,
            "risk_source": source,
            "max_risk": self.max_risk,
            "registered": registered,
            "session": self.session_id,
            "reason_key": key,
            "reason": _t(key, **(params or {})) if key else "",
        }
        if extra:
            d.update({k: v for k, v in extra.items() if k != "eligible"})
        return d

    def _record(self, event, tool, dg, risk, basis, approver, reason_key,
                reason, extra=None):
        rec = {
            "ts": self._ts_text(),
            "ts_epoch": self._now(),
            "event": event,
            "session": self.session_id,
            "tool": str(tool or ""),
            "digest": dg,
            "risk": risk,
            "basis": basis,
            "approver": str(approver or ""),
            "reason_key": reason_key or "",
            "reason": reason or "",
        }
        if extra:
            rec.update(extra)
        return _write_record(rec, self.audit_path)

    # -- 查询 -------------------------------------------------
    def evaluate(self, tool, args=None, risk=None):
        """判定这一条要不要问。纯判定（除更新命中计数），不弹窗、不执行工具。

        返回 dict，关键字段：
          ``action``  allow（记忆命中）/ confirm（必须问人）
          ``basis``   memory / first_time / args_changed / red_line_* / over_cap /
                      session_closed / no_session / disabled
          ``eligible`` 人工批准后是否允许写入记忆
        """
        args = args or {}
        dg = _digest(tool, args)
        resolved, source = _resolve_risk(tool, args, risk)
        registered = _is_registered(tool)
        with self._lock:
            if self._closed:
                return self._decision(
                    "confirm", "session_closed",
                    "safety.approval_memory.session_closed", {}, tool, dg,
                    resolved, "closed", registered, {"eligible": False})
            if not self.session_id:
                return self._decision(
                    "confirm", "no_session",
                    "safety.approval_memory.no_session", {}, tool, dg,
                    resolved, "no_session", registered, {"eligible": False})
            if not self.enabled:
                return self._decision(
                    "confirm", "disabled",
                    "safety.approval_memory.disabled", {}, tool, dg,
                    resolved, "disabled", registered, {"eligible": False})

            el = _eligibility(tool, args, risk=risk, max_risk=self.max_risk)
            if not el["eligible"]:
                return self._decision(
                    "confirm", el["basis"], el["reason_key"],
                    el["reason_params"], tool, dg, el["risk"], el["risk_source"],
                    el["registered"], {"eligible": False})

            self._purge_locked()
            hit = self._entries.get(dg)
            if hit and hit.get("tool") == str(tool or ""):
                hit["last_used_at"] = self._now()
                hit["hits"] = int(hit.get("hits") or 0) + 1
                return self._decision(
                    "allow", "memory", "safety.approval_memory.remembered", {},
                    tool, dg, el["risk"], el["risk_source"], el["registered"],
                    {"eligible": True})

            same_tool = any(v.get("tool") == str(tool or "")
                            for v in self._entries.values())
            key = ("safety.approval_memory.args_changed" if same_tool
                   else "safety.approval_memory.first_time")
            basis = "args_changed" if same_tool else "first_time"
            return self._decision(
                "confirm", basis, key, {}, tool, dg, el["risk"],
                el["risk_source"], el["registered"], {"eligible": True})

    # -- 记忆写入 ---------------------------------------------
    def remember(self, tool, args=None, risk=None):
        """把一条「人工已批准」写进本会话记忆。

        返回 ``{"ok": bool, "why": str, "digest": str, "risk": str}``。
        critical / 未登记 / 超上限 / 会话已关闭 / 无会话标识 → **拒绝写入**。
        """
        args = args or {}
        dg = _digest(tool, args)
        with self._lock:
            if self._closed:
                return {"ok": False, "why": "session_closed",
                        "digest": dg, "risk": _norm_risk(risk) or _RED_LINE}
            if not self.session_id:
                return {"ok": False, "why": "no_session",
                        "digest": dg, "risk": _norm_risk(risk) or _RED_LINE}
            if not self.enabled:
                return {"ok": False, "why": "disabled",
                        "digest": dg, "risk": _norm_risk(risk) or _RED_LINE}
            el = _eligibility(tool, args, risk=risk, max_risk=self.max_risk)
            if not el["eligible"]:
                why = el["basis"]
                self._record(
                    "remember_refused", tool, dg, el["risk"], el["basis"], "",
                    el["reason_key"], _t(el["reason_key"], **el["reason_params"]))
                return {"ok": False, "why": why, "digest": dg, "risk": el["risk"]}
            now = self._now()
            self._entries[dg] = {
                "tool": str(tool or ""),
                "risk": el["risk"],
                "created_at": now,
                "last_used_at": now,
                "hits": 0,
                "args_brief": _brief_args(args),
            }
            self._record("remember", tool, dg, el["risk"], "memory", "",
                         "safety.approval_memory.remembered",
                         _t("safety.approval_memory.remembered"))
            return {"ok": True, "why": "", "digest": dg, "risk": el["risk"]}

    # -- 单条决策 ---------------------------------------------
    def approve(self, tool, args=None, risk=None, approver="user",
                basis="human", batch_id="", allow_red_line=False):
        """人工批准一条。返回决策 dict（``action`` 可能是 allow / confirm）。

        ``allow_red_line=False``（默认）时，critical / 未登记工具**拒绝放行**，
        返回 ``action="confirm"``。只有批量接口的 ``per_item`` 显式点 True 时才传
        ``allow_red_line=True`` —— 那种情况仍然不会写入记忆。
        """
        args = args or {}
        pre = self.evaluate(tool, args, risk=risk)
        dg = pre["digest"]
        # 会话已关闭 / 无会话标识：连「人工逐条批准」也不放行（fail-closed）
        if pre["basis"] in ("session_closed", "no_session"):
            self._record("defer", tool, dg, pre["risk"], pre["basis"],
                         approver, pre["reason_key"], pre["reason"],
                         {"batch_id": batch_id})
            return dict(pre, approver=approver, approved=False)
        if pre["action"] == "allow":
            self._record("allow", tool, dg, pre["risk"], "memory",
                         approver, "safety.approval_memory.remembered",
                         _t("safety.approval_memory.remembered"),
                         {"batch_id": batch_id})
            return dict(pre, approver=approver, approved=True)

        if not pre["eligible"] and not allow_red_line:
            self._record("defer", tool, dg, pre["risk"], pre["basis"],
                         approver, pre["reason_key"], pre["reason"],
                         {"batch_id": batch_id})
            return dict(pre, approver=approver, approved=False)

        remembered = False
        if pre["eligible"]:
            got = self.remember(tool, args, risk=risk)
            remembered = bool(got.get("ok"))
        basis_used = basis if pre["eligible"] else "human_explicit"
        self._record("allow", tool, dg, pre["risk"], basis_used, approver,
                     "safety.approval_memory.approver_human",
                     _t("safety.approval_memory.approver_human"),
                     {"batch_id": batch_id, "remembered": remembered})
        out = dict(pre, action="allow", basis=basis_used, approver=approver,
                   approved=True, remembered=remembered)
        return out

    def deny(self, tool, args=None, risk=None, approver="user",
             basis="human", reason_key="safety.approval_memory.denied",
             batch_id="", extra=None, reason_params=None):
        """拒绝一条并留痕；显式拒绝（human / batch_deny）同时撤销该摘要的记忆。"""
        args = args or {}
        pre = self.evaluate(tool, args, risk=risk)
        reason = _t(reason_key, **(reason_params or {})) if reason_key else ""
        rec_extra = dict(extra or {})
        if reason_params:
            rec_extra["reason_params"] = dict(reason_params)
        rec_extra["batch_id"] = batch_id
        self._record("deny", tool, pre["digest"], pre["risk"], basis, approver,
                     reason_key, reason, rec_extra)
        if basis in ("human", "batch_deny"):
            with self._lock:
                revoked = self._entries.pop(pre["digest"], None)
            if revoked is not None:
                self._record("forget", tool, pre["digest"], pre["risk"], "revoked_by_deny", approver, "", "")
        return dict(pre, action="deny", basis=basis, approver=approver,
                    approved=False, reason_key=reason_key, reason=reason,
                    **{k: v for k, v in rec_extra.items()
                       if k != "reason_params"})

    def handle_choice(self, tool, args=None, choice=None, risk=None,
                      approver="user", timeout=None, batch_id=""):
        """把一次「人/通道的回答」翻译成决策。

        ``choice`` 取值：``approve`` / ``deny`` / ``timeout`` /
        ``empty`` / ``cancelled`` / ``None``。**超时与无回答一律按拒绝处理**
        （fail-closed），并附带任务状态说明（是否执行、能否续跑）。
        """
        c = str(choice or "").strip().lower()
        state = {"fail_closed": True, "task_state": "paused", "executed": False, "resumable": True}
        if c in ("approve", "allow", "approved", "yes", "y", "批准", "允许", "同意"):
            # 这是「人对这一条明确点了允许」：critical / 未登记也放行，但绝不记忆
            return self.approve(tool, args, risk=risk, approver=approver,
                                basis="human", batch_id=batch_id,
                                allow_red_line=True)
        if c in ("deny", "reject", "no", "n", "拒绝", "否"):
            return self.deny(tool, args, risk=risk, approver=approver,
                             basis="human", batch_id=batch_id)
        if c in ("timeout", "timed_out"):
            seconds = _coerce_int(timeout if timeout is not None else DEFAULT_CONFIRM_TIMEOUT,
                                  DEFAULT_CONFIRM_TIMEOUT, 0)
            d = self.deny(tool, args, risk=risk, approver=approver,
                          basis="timeout",
                          reason_key="safety.approval_memory.timeout",
                          batch_id=batch_id, reason_params={"seconds": seconds},
                          extra=dict(state, timeout_seconds=seconds))
            d["resume_hint"] = _t("safety.approval_memory.timeout_state")
            return d
        # empty / cancelled / 其它未知回答：fail-closed，但**不是超时**，也不是人拒绝
        d = self.deny(tool, args, risk=risk, approver=approver,
                      basis="no_answer",
                      reason_key="safety.approval_memory.no_answer",
                      batch_id=batch_id, extra=state)
        d["resume_hint"] = d["reason"]
        return d

    # -- 批量审批 ---------------------------------------------
    def build_queue(self, items, limit=None):
        """列出待审批队列（最多 N 条）。不执行、不批准，只是「摆出来」。

        ``items`` 支持 ``(tool, args)`` / ``(tool, args, risk)`` 元组，或
        ``{"tool","args","risk"}`` 字典。返回的 ``entries`` 里保留原始 ``args``
        供 ``apply_batch`` 二次判定（防 TOCTOU），**序列化留痕时不要带它**。
        """
        seq = list(items or [])
        cap = _coerce_int(limit if limit is not None else self.batch_limit,
                          self.batch_limit, 1, _MAX_BATCH_LIMIT)
        entries = []
        for i, item in enumerate(seq[:cap]):
            tool, args, risk = _unpack_item(item)
            d = self.evaluate(tool, args, risk=risk)
            entries.append({
                "index": i,
                "tool": d["tool"],
                "args": args,
                "digest": d["digest"],
                "risk": d["risk"],
                "action": d["action"],
                "basis": d["basis"],
                "eligible": d["eligible"],
                "red_line": str(d["basis"]).startswith("red_line_"),
                "reason_key": d["reason_key"],
                "reason": d["reason"],
                "args_brief": _brief_args(args),
            })
        rest = max(0, len(seq) - len(entries))
        return {
            "limit": cap,
            "total": len(seq),
            "listed": len(entries),
            "truncated": rest > 0,
            "remaining": rest,
            "entries": entries,
            "notice": (_t("safety.approval_memory.batch_truncated",
                          limit=cap, rest=rest) if rest else
                       (_t("safety.approval_memory.batch_empty")
                        if not entries else "")),
        }

    def apply_batch(self, queue, choice="deny_all", per_item=None,
                    approver="user"):
        """对 ``build_queue`` 的结果执行批量审批。

        ``choice``：
          - ``allow_all``：对可记忆条目按人工批准处理；**红线条目只 deferred**；
          - ``deny_all``：全部拒绝；
          - ``per_item``：按 ``{index: True/False}`` 逐条处理，未指定的按拒绝
            （fail-closed）；红线条目只有在显式 True 时才放行，且不写入记忆。
        """
        entries = queue.get("entries") if isinstance(queue, dict) else list(queue or [])
        entries = list(entries or [])
        remaining = _coerce_int(queue.get("remaining") if isinstance(queue, dict) else 0, 0, 0)
        batch_id = "b%d-%d" % (int(self._now() * 1000), id(entries) & 0xFFFF)
        c = str(choice or "").strip().lower()
        per_item = per_item or {}
        results = []
        counts = {"allowed": 0, "denied": 0, "deferred": 0, "memory": 0,
                  "human": 0, "not_listed": remaining}
        red_line_deferred = []

        for e in entries:
            idx = e.get("index")
            tool, args, risk = _unpack_item(e)
            if c in ("deny_all", "deny", "reject_all"):
                r = self.deny(tool, args, risk=risk, approver=approver,
                              basis="batch_deny", batch_id=batch_id)
                counts["denied"] += 1
            elif c in ("allow_all", "allow", "approve_all"):
                # 关键：先重新判定（不信任队列里的旧结论），红线条目直接 deferred
                pre = self.evaluate(tool, args, risk=risk)
                if str(pre["basis"]).startswith("red_line_") or not pre["eligible"]:
                    r = self._deferred(tool, pre, approver, batch_id)
                    counts["deferred"] += 1
                    if r.get("red_line"):
                        red_line_deferred.append(idx)
                else:
                    r = self.approve(tool, args, risk=risk, approver=approver,
                                     basis="human_batch", batch_id=batch_id)
                    counts["allowed"] += 1
                    counts["memory" if r.get("basis") == "memory" else "human"] += 1
            elif c in ("per_item", "per-item", "each"):
                picked = _pick(per_item, idx)
                if picked is None:
                    r = self.deny(
                        tool, args, risk=risk, approver=approver,
                        basis="per_item_missing",
                        reason_key="safety.approval_memory.batch_per_item_default_deny",
                        batch_id=batch_id)
                    counts["denied"] += 1
                elif picked:
                    r = self.approve(tool, args, risk=risk, approver=approver,
                                     basis="human_explicit", batch_id=batch_id,
                                     allow_red_line=True)
                    counts["allowed"] += 1
                    counts["memory" if r.get("basis") == "memory" else "human"] += 1
                else:
                    r = self.deny(tool, args, risk=risk, approver=approver,
                                  basis="human", batch_id=batch_id)
                    counts["denied"] += 1
            else:
                r = self.deny(tool, args, risk=risk, approver=approver,
                              basis="unknown_choice", batch_id=batch_id)
                counts["denied"] += 1

            results.append({
                "index": idx,
                "tool": r.get("tool"),
                "digest": r.get("digest"),
                "risk": r.get("risk"),
                "action": r.get("action"),
                "basis": r.get("basis"),
                "approved": bool(r.get("approved")),
                "remembered": bool(r.get("remembered")),
                "approver": r.get("approver"),
                "reason_key": r.get("reason_key"),
                "reason": r.get("reason"),
            })

        return {
            "batch_id": batch_id,
            "choice": c,
            "results": results,
            "summary": counts,
            "remaining": remaining,
            "red_line_deferred": red_line_deferred,
        }

    def _deferred(self, tool, pre, approver, batch_id):
        red = str(pre["basis"]).startswith("red_line_")
        key = "safety.approval_memory.batch_red_line_deferred" if red else (pre.get("reason_key") or "")
        reason = _t("safety.approval_memory.batch_red_line_deferred") if red else (pre.get("reason") or "")
        self._record("defer", tool, pre["digest"], pre["risk"], pre["basis"], approver, key, reason, {"batch_id": batch_id})
        return dict(pre, action="confirm", approved=False, approver=approver,
                    reason_key=key, reason=reason, red_line=red)

    # -- 会话生命周期 -----------------------------------------
    def close(self):
        """会话结束：清空全部记忆并停止记录（记忆立即失效）。"""
        with self._lock:
            if self._closed:
                return False
            self._entries.clear()
            self._closed = True
            self._record("session_close", "", "", "", "session_end", "",
                         "", _t("safety.approval_memory.session_closed"))
            return True

    def snapshot(self):
        """给诊断/测试看的只读快照（不含原始参数）。"""
        with self._lock:
            return {
                "session": self.session_id,
                "closed": self._closed,
                "enabled": self.enabled,
                "max_risk": self.max_risk,
                "ttl": self.ttl,
                "batch_limit": self.batch_limit,
                "entries": [
                    {"tool": v.get("tool"), "risk": v.get("risk"),
                     "digest": k, "hits": v.get("hits"),
                     "args_brief": v.get("args_brief")}
                    for k, v in self._entries.items()
                ],
            }

    # -- 会话级入口（类方法，避免新增模块级公开符号）----------
    @classmethod
    def for_session(cls, session_id, **kw):
        """取（或创建）某会话的审批记忆；空 id 返回不可记忆实例。"""
        return _get_memory(session_id, **kw)

    @classmethod
    def end_session(cls, session_id):
        """会话结束：清空并移除记忆。返回是否确实结束了一个会话。"""
        return _end_session(session_id)

    @classmethod
    def is_session_active(cls, session_id):
        return _session_active(session_id)

    @classmethod
    def active_sessions(cls):
        return _active_sessions()

    @classmethod
    def read_records(cls, **kw):
        """查询留痕（按工具 / 事件 / 会话 / 条数过滤）。"""
        return _records(**kw)

    @classmethod
    def i18n_keys(cls):
        return _i18n_keys()

    @classmethod
    def missing_translations(cls):
        return _missing_translations()


# ── 工具函数 ────────────────────────────────────────────────

def _unpack_item(item):
    """把 ``(tool, args[, risk])`` / ``{"tool","args","risk"}`` 拆成三元组。"""
    if isinstance(item, dict):
        return (str(item.get("tool") or ""), item.get("args") or {},
                item.get("risk"))
    if isinstance(item, (list, tuple)):
        if len(item) >= 3:
            return str(item[0] or ""), item[1] or {}, item[2]
        if len(item) == 2:
            return str(item[0] or ""), item[1] or {}, None
        if len(item) == 1:
            return str(item[0] or ""), {}, None
    return str(item or ""), {}, None


def _pick(per_item, idx):
    """从 ``{index: bool}`` / ``[bool, ...]`` 里取逐条选择；None 与缺键都算「未指定」。"""
    try:
        if isinstance(per_item, dict):
            if idx in per_item:
                return None if (v := per_item[idx]) is None else bool(v)
            if str(idx) in per_item:
                return None if (v := per_item[str(idx)]) is None else bool(v)
            return None
        if isinstance(per_item, (list, tuple)):
            if isinstance(idx, int) and 0 <= idx < len(per_item):
                return None if (v := per_item[idx]) is None else bool(v)
            return None
    except Exception:                                       # noqa: BLE001
        return None
    return None


# ── 会话注册表（私有；对外统一走 ApprovalMemory 的类方法）──────

def _get_memory(session_id, **kw):
    """取（或创建）某会话的审批记忆。空 session_id 返回不可记忆实例。"""
    sid = str(session_id or "")
    with _REGISTRY_LOCK:
        m = _REGISTRY.get(sid)
        if m is None or m.closed:
            m = ApprovalMemory(sid, **kw)
            _REGISTRY[sid] = m
        return m


def _end_session(session_id):
    """会话结束：清空并移除该会话的记忆。返回是否确实结束了一个会话。"""
    sid = str(session_id or "")
    with _REGISTRY_LOCK:
        m = _REGISTRY.pop(sid, None)
    if m is not None:
        m.close()
        return True
    return False


def _session_active(session_id):
    with _REGISTRY_LOCK:
        m = _REGISTRY.get(str(session_id or ""))
    return bool(m is not None and not m.closed)


def _active_sessions():
    with _REGISTRY_LOCK:
        return sorted(k for k, v in _REGISTRY.items() if not v.closed)


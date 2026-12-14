# -*- coding: utf-8 -*-
"""``self_eval_gate`` 的国际化词条块（纯数据，无判定逻辑）。

【单向依赖】本模块**不得** import ``self_eval_gate``。判定模块单向依赖本模块；
反向 import 会成环。判定逻辑、三态结论、``REASONS`` 仍全部留在判定模块。

内容
----
10 条 ``MSG_*`` message_id、``MESSAGE_IDS``、``SUPPORTED_LANGUAGES``、
``FALLBACK_LANGUAGE`` 与 ``I18N``（10 语种 x 10 条）。``MSG_*`` 常量必须与
词条同址：``I18N`` 的键就是这些常量，拆到两个文件会让键和值分居。

判定模块用 ``from .self_eval_gate_i18n import ...`` 显式再导出，因此
``self_eval_gate.I18N`` / ``self_eval_gate.MSG_*`` 等既有访问路径保持不变；
本次拆分不改变任何一条文案、任何占位符与任何判定行为。
"""
from __future__ import annotations

MSG_HARD_GATE = "self_eval_gate.msg.hard_gate"
MSG_HARD_GATE_UNREPORTED = "self_eval_gate.msg.hard_gate_unreported"
MSG_IMPROVED = "self_eval_gate.msg.improved"
MSG_EQUAL_REJECTED = "self_eval_gate.msg.equal_rejected"
MSG_EQUAL_ALLOWED = "self_eval_gate.msg.equal_allowed"
MSG_DECREASED = "self_eval_gate.msg.decreased"
MSG_INCOMPLETE = "self_eval_gate.msg.incomplete"
MSG_SURFACE_MISMATCH = "self_eval_gate.msg.surface_mismatch"
MSG_CANDIDATE_MISSING = "self_eval_gate.msg.candidate_missing"
MSG_EMPTY = "self_eval_gate.msg.empty"

#: 所有词条 id（顺序固定，便于测试逐条核对）。
MESSAGE_IDS = (
    MSG_HARD_GATE,
    MSG_HARD_GATE_UNREPORTED,
    MSG_IMPROVED,
    MSG_EQUAL_REJECTED,
    MSG_EQUAL_ALLOWED,
    MSG_DECREASED,
    MSG_INCOMPLETE,
    MSG_SURFACE_MISMATCH,
    MSG_CANDIDATE_MISSING,
    MSG_EMPTY,
)

#: 10 个语种。缺语种不是「少翻译一条」，而是交付出错，测试会逐条判红。
SUPPORTED_LANGUAGES = (
    "zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW",
)

#: 语言代码不认识时的显式降级目标（不静默返回空串）。
FALLBACK_LANGUAGE = "en"

#: 词条块。占位符集合必须逐语种一致：
#:   hard_gate              -> {gates} {baseline} {candidate}
#:   hard_gate_unreported   -> {gates}
#:   improved               -> {baseline} {candidate} {delta} {regressions}
#:   equal_rejected         -> {baseline} {candidate} {regressions}
#:   equal_allowed          -> {baseline} {candidate} {regressions}
#:   decreased              -> {baseline} {candidate} {delta} {regressions}
#:   incomplete             -> {missing}
#:   surface_mismatch       -> {missing} {extra}
#:   candidate_missing      -> 无
#:   empty                  -> 无
I18N = {
    "zh": {
        MSG_HARD_GATE:
            "被硬门槛拦下，与总分无关：{gates}。总分 {baseline} → {candidate} "
            "不参与判定。",
        MSG_HARD_GATE_UNREPORTED:
            "硬门槛未完整上报（缺 {gates}），无法证明干净，按证据不足处理。",
        MSG_IMPROVED:
            "总分提升：{baseline} → {candidate}（{delta} 基点）。退化项："
            "{regressions}。",
        MSG_EQUAL_REJECTED:
            "总分持平：{baseline} → {candidate}；等分不代表有收益，默认不合入。"
            "退化项：{regressions}。",
        MSG_EQUAL_ALLOWED:
            "总分持平：{baseline} → {candidate}；调用方显式 allow_equal=True "
            "放行。退化项：{regressions}。",
        MSG_DECREASED:
            "总分下降：{baseline} → {candidate}（{delta} 基点）。退化项："
            "{regressions}。",
        MSG_INCOMPLETE:
            "证据不完整，缺项：{missing}；不按通过处理。",
        MSG_SURFACE_MISMATCH:
            "评估面与 expected_items 不一致：至少一侧缺 {missing}，多 {extra}；"
            "不按通过处理。",
        MSG_CANDIDATE_MISSING:
            "候选侧没有读数（本轮未跑或被跳过）；不按通过处理。",
        MSG_EMPTY:
            "评估项为空，无法比较；空集合的「全部通过」不成立。",
    },
    "en": {
        MSG_HARD_GATE:
            "Blocked by a hard gate; this is independent of the total score: "
            "{gates}. Total {baseline} -> {candidate} does not affect the "
            "verdict.",
        MSG_HARD_GATE_UNREPORTED:
            "Hard gates were not fully reported (missing: {gates}); "
            "cleanliness is unproven, so evidence is insufficient.",
        MSG_IMPROVED:
            "Total improved: {baseline} -> {candidate} ({delta} basis points). "
            "Regressed items: {regressions}.",
        MSG_EQUAL_REJECTED:
            "Total is unchanged: {baseline} -> {candidate}; no gain means no "
            "merge under the default policy. Regressed items: {regressions}.",
        MSG_EQUAL_ALLOWED:
            "Total is unchanged: {baseline} -> {candidate}; explicitly allowed "
            "via allow_equal=True. Regressed items: {regressions}.",
        MSG_DECREASED:
            "Total decreased: {baseline} -> {candidate} ({delta} basis points). "
            "Regressed items: {regressions}.",
        MSG_INCOMPLETE:
            "Evidence is incomplete; missing items: {missing}; this is not "
            "treated as a pass.",
        MSG_SURFACE_MISMATCH:
            "The evaluation surface does not match expected_items: missing on "
            "at least one side {missing}, extra {extra}; not a pass.",
        MSG_CANDIDATE_MISSING:
            "No candidate-side readings (this round did not run or was "
            "skipped); this is not treated as a pass.",
        MSG_EMPTY:
            "There are no evaluation items to compare; an empty set cannot be "
            "'all passing'.",
    },
    "ja": {
        MSG_HARD_GATE:
            "ハードゲートで阻止されました。総合スコアとは無関係です：{gates}。"
            "総合 {baseline} → {candidate} は判定に影響しません。",
        MSG_HARD_GATE_UNREPORTED:
            "ハードゲートの報告が不完全です（欠落：{gates}）。クリーンである"
            "ことを証明できないため、証拠不足として扱います。",
        MSG_IMPROVED:
            "総合スコアが向上しました：{baseline} → {candidate}（{delta} "
            "ベーシスポイント）。退行項目：{regressions}。",
        MSG_EQUAL_REJECTED:
            "総合スコアは同等です：{baseline} → {candidate}。同等は収益を"
            "意味しないため、既定ではマージしません。退行項目：{regressions}。",
        MSG_EQUAL_ALLOWED:
            "総合スコアは同等です：{baseline} → {candidate}。allow_equal=True "
            "の明示指定により許可されました。退行項目：{regressions}。",
        MSG_DECREASED:
            "総合スコアが低下しました：{baseline} → {candidate}（{delta} "
            "ベーシスポイント）。退行項目：{regressions}。",
        MSG_INCOMPLETE:
            "証拠が不完全です。欠落項目：{missing}。合格として扱いません。",
        MSG_SURFACE_MISMATCH:
            "評価面が expected_items と一致しません。少なくとも片側で欠落 "
            "{missing}、余剰 {extra}。合格として扱いません。",
        MSG_CANDIDATE_MISSING:
            "候補側の測定値がありません（今回未実行またはスキップ）。合格と"
            "して扱いません。",
        MSG_EMPTY:
            "評価項目が空のため比較できません。空集合の「すべて合格」は"
            "成立しません。",
    },
    "ko": {
        MSG_HARD_GATE:
            "하드 게이트에 의해 차단되었습니다. 총점과는 무관합니다: {gates}. "
            "총점 {baseline} → {candidate} 는 판정에 영향을 주지 않습니다.",
        MSG_HARD_GATE_UNREPORTED:
            "하드 게이트가 완전히 보고되지 않았습니다(누락: {gates}). 깨끗함을 "
            "증명할 수 없어 증거 부족으로 처리합니다.",
        MSG_IMPROVED:
            "총점 상승: {baseline} → {candidate}({delta} 베이시스 포인트). "
            "퇴행 항목: {regressions}.",
        MSG_EQUAL_REJECTED:
            "총점 동일: {baseline} → {candidate}. 동점은 이득이 아니므로 기본 "
            "정책상 병합하지 않습니다. 퇴행 항목: {regressions}.",
        MSG_EQUAL_ALLOWED:
            "총점 동일: {baseline} → {candidate}. allow_equal=True 로 명시 "
            "허용되었습니다. 퇴행 항목: {regressions}.",
        MSG_DECREASED:
            "총점 하락: {baseline} → {candidate}({delta} 베이시스 포인트). "
            "퇴행 항목: {regressions}.",
        MSG_INCOMPLETE:
            "증거가 불완전합니다. 누락 항목: {missing}. 통과로 처리하지 "
            "않습니다.",
        MSG_SURFACE_MISMATCH:
            "평가면이 expected_items 와 일치하지 않습니다. 적어도 한쪽에서 누락 "
            "{missing}, 초과 {extra}. 통과로 처리하지 않습니다.",
        MSG_CANDIDATE_MISSING:
            "후보 측 측정값이 없습니다(이번 라운드 미실행 또는 건너뜀). 통과로 "
            "처리하지 않습니다.",
        MSG_EMPTY:
            "평가 항목이 없어 비교할 수 없습니다. 빈 집합의 '모두 통과'는 "
            "성립하지 않습니다.",
    },
    "es": {
        MSG_HARD_GATE:
            "Bloqueado por una compuerta estricta; esto es independiente de la "
            "puntuación total: {gates}. El total {baseline} → {candidate} no "
            "afecta al veredicto.",
        MSG_HARD_GATE_UNREPORTED:
            "Las compuertas estrictas no se informaron por completo (faltan: "
            "{gates}); no se puede demostrar que estén limpias, así que la "
            "evidencia es insuficiente.",
        MSG_IMPROVED:
            "Puntuación total mejorada: {baseline} → {candidate} ({delta} puntos "
            "base). Elementos con regresión: {regressions}.",
        MSG_EQUAL_REJECTED:
            "La puntuación total no cambia: {baseline} → {candidate}; igualar no "
            "aporta beneficio, así que no se fusiona por defecto. Elementos con "
            "regresión: {regressions}.",
        MSG_EQUAL_ALLOWED:
            "La puntuación total no cambia: {baseline} → {candidate}; se permitió "
            "explícitamente con allow_equal=True. Elementos con regresión: "
            "{regressions}.",
        MSG_DECREASED:
            "Puntuación total reducida: {baseline} → {candidate} ({delta} puntos "
            "base). Elementos con regresión: {regressions}.",
        MSG_INCOMPLETE:
            "La evidencia está incompleta; elementos faltantes: {missing}; no se "
            "trata como aprobado.",
        MSG_SURFACE_MISMATCH:
            "La superficie de evaluación no coincide con expected_items: faltan "
            "en algún lado {missing}, sobran {extra}; no es aprobado.",
        MSG_CANDIDATE_MISSING:
            "No hay lecturas del lado candidato (esta ronda no se ejecutó o se "
            "omitió); no se trata como aprobado.",
        MSG_EMPTY:
            "No hay elementos de evaluación que comparar; un conjunto vacío no "
            "puede estar 'todo aprobado'.",
    },
    "fr": {
        MSG_HARD_GATE:
            "Bloqué par une barrière stricte ; cela est indépendant du score "
            "total : {gates}. Le total {baseline} → {candidate} n'influence pas "
            "le verdict.",
        MSG_HARD_GATE_UNREPORTED:
            "Les barrières strictes n'ont pas été entièrement rapportées "
            "(manquantes : {gates}) ; l'absence de défaut n'est pas prouvée, "
            "donc les preuves sont insuffisantes.",
        MSG_IMPROVED:
            "Score total en hausse : {baseline} → {candidate} ({delta} points de "
            "base). Éléments en régression : {regressions}.",
        MSG_EQUAL_REJECTED:
            "Score total inchangé : {baseline} → {candidate} ; l'égalité "
            "n'apporte aucun gain, donc pas de fusion par défaut. Éléments en "
            "régression : {regressions}.",
        MSG_EQUAL_ALLOWED:
            "Score total inchangé : {baseline} → {candidate} ; autorisé "
            "explicitement via allow_equal=True. Éléments en régression : "
            "{regressions}.",
        MSG_DECREASED:
            "Score total en baisse : {baseline} → {candidate} ({delta} points de "
            "base). Éléments en régression : {regressions}.",
        MSG_INCOMPLETE:
            "Les preuves sont incomplètes ; éléments manquants : {missing} ; ce "
            "n'est pas considéré comme une réussite.",
        MSG_SURFACE_MISMATCH:
            "La surface d'évaluation ne correspond pas à expected_items : "
            "manquants d'un côté {missing}, en trop {extra} ; ce n'est pas "
            "considéré comme une réussite.",
        MSG_CANDIDATE_MISSING:
            "Aucune mesure côté candidat (cette manche n'a pas été exécutée ou a "
            "été ignorée) ; ce n'est pas considéré comme une réussite.",
        MSG_EMPTY:
            "Aucun élément d'évaluation à comparer ; un ensemble vide ne peut "
            "pas être « tout réussi ».",
    },
    "de": {
        MSG_HARD_GATE:
            "Durch ein hartes Gate blockiert; das ist unabhängig von der "
            "Gesamtpunktzahl: {gates}. Die Gesamtpunktzahl {baseline} → "
            "{candidate} beeinflusst das Urteil nicht.",
        MSG_HARD_GATE_UNREPORTED:
            "Harte Gates wurden nicht vollständig gemeldet (fehlend: {gates}); "
            "Sauberkeit ist nicht belegt, daher sind die Belege unzureichend.",
        MSG_IMPROVED:
            "Gesamtpunktzahl verbessert: {baseline} → {candidate} ({delta} "
            "Basispunkte). Verschlechterte Elemente: {regressions}.",
        MSG_EQUAL_REJECTED:
            "Gesamtpunktzahl unverändert: {baseline} → {candidate}; Gleichstand "
            "bringt keinen Nutzen, daher standardmäßig kein Merge. "
            "Verschlechterte Elemente: {regressions}.",
        MSG_EQUAL_ALLOWED:
            "Gesamtpunktzahl unverändert: {baseline} → {candidate}; ausdrücklich "
            "per allow_equal=True erlaubt. Verschlechterte Elemente: "
            "{regressions}.",
        MSG_DECREASED:
            "Gesamtpunktzahl gesunken: {baseline} → {candidate} ({delta} "
            "Basispunkte). Verschlechterte Elemente: {regressions}.",
        MSG_INCOMPLETE:
            "Die Belege sind unvollständig; fehlende Elemente: {missing}; dies "
            "gilt nicht als bestanden.",
        MSG_SURFACE_MISMATCH:
            "Die Bewertungsoberfläche stimmt nicht mit expected_items überein: "
            "fehlend auf mindestens einer Seite {missing}, zusätzlich {extra}; "
            "dies gilt nicht als bestanden.",
        MSG_CANDIDATE_MISSING:
            "Keine Messwerte auf der Kandidatenseite (diese Runde wurde nicht "
            "ausgeführt oder übersprungen); dies gilt nicht als bestanden.",
        MSG_EMPTY:
            "Es gibt keine Bewertungselemente zum Vergleichen; eine leere Menge "
            "kann nicht 'alles bestanden' sein.",
    },
    "ru": {
        MSG_HARD_GATE:
            "Заблокировано жёстким шлюзом; это не зависит от общего балла: "
            "{gates}. Итог {baseline} → {candidate} не влияет на вердикт.",
        MSG_HARD_GATE_UNREPORTED:
            "Жёсткие шлюзы сообщены не полностью (отсутствуют: {gates}); "
            "чистота не доказана, поэтому доказательств недостаточно.",
        MSG_IMPROVED:
            "Общий балл вырос: {baseline} → {candidate} ({delta} базисных "
            "пунктов). Провалившиеся пункты: {regressions}.",
        MSG_EQUAL_REJECTED:
            "Общий балл не изменился: {baseline} → {candidate}; равенство не "
            "даёт выгоды, поэтому по умолчанию не сливаем. Провалившиеся "
            "пункты: {regressions}.",
        MSG_EQUAL_ALLOWED:
            "Общий балл не изменился: {baseline} → {candidate}; разрешено явно "
            "через allow_equal=True. Провалившиеся пункты: {regressions}.",
        MSG_DECREASED:
            "Общий балл снизился: {baseline} → {candidate} ({delta} базисных "
            "пунктов). Провалившиеся пункты: {regressions}.",
        MSG_INCOMPLETE:
            "Доказательства неполны; отсутствующие пункты: {missing}; это не "
            "считается прохождением.",
        MSG_SURFACE_MISMATCH:
            "Поверхность оценки не совпадает с expected_items: не хватает с "
            "одной стороны {missing}, лишние {extra}; это не прохождение.",
        MSG_CANDIDATE_MISSING:
            "Нет измерений на стороне кандидата (этот раунд не запускался или "
            "пропущен); это не считается прохождением.",
        MSG_EMPTY:
            "Нет пунктов оценки для сравнения; пустое множество не может быть "
            "'всё пройдено'.",
    },
    "pt": {
        MSG_HARD_GATE:
            "Bloqueado por um portão rígido; isto é independente da pontuação "
            "total: {gates}. O total {baseline} → {candidate} não afeta o "
            "veredito.",
        MSG_HARD_GATE_UNREPORTED:
            "Os portões rígidos não foram totalmente reportados (faltando: "
            "{gates}); a limpeza não está provada, então a evidência é "
            "insuficiente.",
        MSG_IMPROVED:
            "Pontuação total melhorou: {baseline} → {candidate} ({delta} "
            "pontos-base). Itens com regressão: {regressions}.",
        MSG_EQUAL_REJECTED:
            "Pontuação total inalterada: {baseline} → {candidate}; igualar não "
            "traz ganho, portanto não há merge por padrão. Itens com regressão: "
            "{regressions}.",
        MSG_EQUAL_ALLOWED:
            "Pontuação total inalterada: {baseline} → {candidate}; permitido "
            "explicitamente via allow_equal=True. Itens com regressão: "
            "{regressions}.",
        MSG_DECREASED:
            "Pontuação total caiu: {baseline} → {candidate} ({delta} "
            "pontos-base). Itens com regressão: {regressions}.",
        MSG_INCOMPLETE:
            "A evidência está incompleta; itens ausentes: {missing}; isto não é "
            "tratado como aprovação.",
        MSG_SURFACE_MISMATCH:
            "A superfície de avaliação não corresponde a expected_items: faltam "
            "em pelo menos um lado {missing}, sobram {extra}; não é aprovação.",
        MSG_CANDIDATE_MISSING:
            "Não há leituras do lado candidato (esta rodada não foi executada ou "
            "foi pulada); isto não é tratado como aprovação.",
        MSG_EMPTY:
            "Não há itens de avaliação para comparar; um conjunto vazio não pode "
            "ser 'tudo aprovado'.",
    },
    "zh-TW": {
        MSG_HARD_GATE:
            "被硬門檻攔下，與總分無關：{gates}。總分 {baseline} → {candidate} "
            "不參與判定。",
        MSG_HARD_GATE_UNREPORTED:
            "硬門檻未完整上報（缺 {gates}），無法證明乾淨，按證據不足處理。",
        MSG_IMPROVED:
            "總分提升：{baseline} → {candidate}（{delta} 基點）。退化項："
            "{regressions}。",
        MSG_EQUAL_REJECTED:
            "總分持平：{baseline} → {candidate}；等分不代表有收益，預設不合入。"
            "退化項：{regressions}。",
        MSG_EQUAL_ALLOWED:
            "總分持平：{baseline} → {candidate}；呼叫方顯式 allow_equal=True "
            "放行。退化項：{regressions}。",
        MSG_DECREASED:
            "總分下降：{baseline} → {candidate}（{delta} 基點）。退化項："
            "{regressions}。",
        MSG_INCOMPLETE:
            "證據不完整，缺項：{missing}；不按通過處理。",
        MSG_SURFACE_MISMATCH:
            "評估面與 expected_items 不一致：至少一側缺 {missing}，多 {extra}；"
            "不按通過處理。",
        MSG_CANDIDATE_MISSING:
            "候選側沒有讀數（本輪未跑或被跳過）；不按通過處理。",
        MSG_EMPTY:
            "評估項為空，無法比較；空集合的「全部通過」不成立。",
    },
}

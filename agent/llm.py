"""Qwen API Wrapper with Token Efficiency"""

import os
from typing import Dict, List, Optional, Tuple
import requests
from loguru import logger
from pydantic import BaseModel


class QwenResponse(BaseModel):
    """Qwen API response model"""
    answer: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    reasoning: Optional[str] = None


class QwenClient:
    """
    Qwen API client with strict token efficiency.

    Features:
    - Evidence-constrained answering
    - Token counting
    - Error handling
    """

    def __init__(self) -> None:
        """Initialize Qwen client with environment config"""
        self.api_key = os.getenv("QWEN_API_KEY")
        self.api_base = os.getenv("QWEN_API_BASE", "https://dashscope.aliyuncs.com/api/v1")
        self.model = os.getenv("QWEN_MODEL", "qwen-max")
        # Multi-sampling for majority voting.
        self.n_samples = int(os.getenv("N_SAMPLES", "1"))
        self.sample_temperature = float(os.getenv("SAMPLE_TEMPERATURE", "0.6"))
        # Thinking mode: scoring favors accuracy (100*Acc*(0.7+0.3*TS)),
        # and budget is huge, so enabling deep reasoning is worth the tokens.
        # When True, multi-choice switches to whole-set output (model reasons
        # through all options in one coherent trace).
        self.thinking = os.getenv("THINKING_ENABLED", "false").lower() == "true"
        # Cumulative tokens spent on adaptive self-consistency (full-doc SC
        # path). Used to gate 3rd-sample tiebreaks so the run stays under the
        # 5M scoring budget (SC base calls + tiebreaks + fallback must fit).
        self._sc_total = 0

        if not self.api_key:
            raise ValueError("QWEN_API_KEY not found in environment")

        logger.info(
            f"QwenClient initialized: model={self.model}, "
            f"n_samples={self.n_samples}, temp={self.sample_temperature}, "
            f"thinking={self.thinking}"
        )

    def build_prompt(
        self,
        question: str,
        options: List[str],
        chunks: List[str],
        multi_choice: bool = False,
        judgment_mode: bool = False,
        max_evidence: int = 5
    ) -> str:
        """
        Build a U-shaped prompt for Qwen.

        U-shape effect: LLMs attend most to the BEGINNING and END of context.
        So decision-critical info (question + options) is placed at BOTH the
        top and bottom, with reference evidence in the middle.

        Two modes:
        - Standard (judgment_mode=False): select correct option(s).
        - Judgment (judgment_mode=True): judge ONE option yes/no (per-option
          recall for multi-choice).

        Args:
            question: The question text
            options: List of option texts
            chunks: Evidence chunks
            multi_choice: If True, prompt asks for multiple letters
            judgment_mode: If True, judge options[0] as correct/incorrect

        Returns:
            Formatted prompt string (U-shaped)
        """
        # Evidence section (limit to max_evidence)
        evidence_text = "\n".join(
            f"[{i+1}] {chunk}" for i, chunk in enumerate(chunks[:max_evidence])
        )

        if judgment_mode:
            # Per-option yes/no judgment — U-shape
            return f"""【判断任务】判断下面选项是否正确。
问题：{question}
待判断选项：{options[0]}

【参考资料】
{evidence_text}

【再次确认】请判断该选项是否正确（符合题意/法规事实/表述无误）。
只输出"正确"或"错误"两个字，不要解释。
输出："""

        # Options section (labeled A/B/C/D)
        options_text = "\n".join(
            f"{chr(65 + i)}. {opt}" for i, opt in enumerate(options)
        )

        if multi_choice:
            rule_line = "多选题：选出所有正确选项，按字母升序输出（如：ABC）"
            example = "ABC"
        else:
            rule_line = "单选题：选出唯一正确选项，只输出一个字母（如：B）"
            example = "B"

        # U-shape: question+options at TOP, evidence in MIDDLE, decision at BOTTOM
        prompt = f"""【答题任务】{rule_line}
问题：{question}
选项：
{options_text}

【参考资料】
{evidence_text}

【再次确认】依据上述参考资料，从选项中选出答案。
{rule_line}。只输出答案字母，不要解释。
输出："""

        return prompt

    def build_calc_extract_prompt(
        self,
        question: str,
        chunks: List[str]
    ) -> str:
        """
        Build prompt for Step 1 of calculation routing: formula extraction.

        Asks the model to identify each product's formula from the evidence,
        substitute the parameters given in the question, and express the
        calculation as a Python arithmetic expression. The expression is then
        executed by safe_eval (no LLM arithmetic).

        Args:
            question: Question text (contains the parameters)
            chunks: Evidence chunks (contain the formulas)

        Returns:
            Extraction prompt string
        """
        evidence_text = "\n".join(
            f"[{i+1}] {chunk}" for i, chunk in enumerate(chunks[:5])
        )
        return f"""你是金融精算助手。根据证据，对问题涉及的每个产品，提取其计算公式并代入参数，用Python算式表达。

【参考资料】
{evidence_text}

【问题（含参数）】
{question}

【要求】
- 找出每个相关产品的计算公式（身故保险金/退保所得/收益等，来自证据）
- 代入问题中给出的具体参数值
- 用Python算式表达，单位统一为"万元"，只允许：数字、+ - * /、括号、max/min/abs/round
- 例如：max(90, 100)、90*1.6、(100-20)*1.05
- 输出严格JSON：{{"产品简称": "python算式"}}

输出JSON："""

    def build_calc_select_prompt(
        self,
        question: str,
        options: List[str],
        computed_text: str
    ) -> str:
        """
        Build prompt for Step 2 of calculation routing: option selection.

        Presents the Python-computed results and asks the model to select the
        option whose stated values and ordering match the computed results.
        U-shaped: question+options at top and bottom.

        Args:
            question: Question text
            options: List of option texts
            computed_text: Formatted computed results (label -> value)

        Returns:
            Selection prompt string
        """
        options_text = "\n".join(
            f"{chr(65 + i)}. {opt}" for i, opt in enumerate(options)
        )
        return f"""【答题任务】单选题：选出与计算结果一致的选项。
问题：{question}
选项：
{options_text}

【Python精确计算结果（万元）】
{computed_text}

【再次确认】哪个选项的数值和排序与上述计算结果一致？只输出答案字母，不要解释。
输出："""

    def build_fulldoc_prompt(
        self,
        question: str,
        options: List[str],
        doc_texts: List[tuple],
        multi_choice: bool = False,
        hint_chunks: Optional[List[str]] = None
    ) -> str:
        """
        Build a prompt that feeds WHOLE referenced documents (long-context).

        For long-document QA, feeding the full referenced document(s) lets the
        model find evidence anywhere in the text — eliminating chunk-level
        recall loss (the dominant failure mode when chunk retrieval misses the
        exact data point). U-shape: question+options at top, full docs in the
        middle, decision cue at bottom.

        hint_chunks: semantically-retrieved top chunks prepended as a "重点段落"
            section. This addresses lost-in-the-middle — for large docs the
            relevant passage may be buried; surfacing it at the top (where LLMs
            attend most) helps the model focus before reading the full doc.

        Args:
            question: Question text
            options: Option texts
            doc_texts: List of (doc_id, full_text) tuples
            multi_choice: If True, prompt for multiple letters
            hint_chunks: Optional semantic top-k chunks to prepend as hints

        Returns:
            U-shaped long-context prompt
        """
        docs_section = "\n\n---\n\n".join(
            f"【文档：{did}】\n{text}" for did, text in doc_texts if text
        )
        options_text = "\n".join(
            f"{chr(65 + i)}. {opt}" for i, opt in enumerate(options)
        )
        if multi_choice:
            rule = "多选题：选出所有正确选项，按字母升序输出（如：ABC）"
        else:
            rule = "单选题：选出唯一正确选项，只输出一个字母（如：B）"

        hint_section = ""
        if hint_chunks:
            hint_text = "\n".join(
                f"[{i+1}] {c}" for i, c in enumerate(hint_chunks[:8])
            )
            hint_section = f"""【重点段落（与问题最相关的原文，请优先参考）】
{hint_text}

"""

        return f"""【答题任务】{rule}
问题：{question}
选项：
{options_text}

{hint_section}【完整文档原文（供通读核对）】
{docs_section}

【再次确认】依据上述资料，从选项中选出答案。{rule}。只输出答案字母，不要解释。
输出："""

    def call_api(
        self,
        prompt: str,
        max_tokens: int = 200,
        temperature: float = 0.1
    ) -> QwenResponse:
        """
        Call Qwen API with token tracking.

        Args:
            prompt: The prompt to send
            max_tokens: Maximum completion tokens
            temperature: Sampling temperature (0.1 for stable single-shot,
                0.6+ for diverse multi-sampling)

        Returns:
            QwenResponse with answer and token counts

        Raises:
            ValueError: If API call fails
        """
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": self.model,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": 0.9,
            # Thinking mode controlled by config. Scoring (100*Acc*(0.7+0.3*TS))
            # favors accuracy, and budget is huge, so deep reasoning is enabled
            # when THINKING_ENABLED=true.
            "enable_thinking": self.thinking
        }

        # Retry with exponential backoff for transient network errors.
        # A single read-timeout must not lose a whole question.
        # Thinking calls are much slower (deep reasoning), use longer timeout.
        # REQUEST_TIMEOUT env override lets patch/retry runs extend the cap
        # beyond the default (DashScope deep-reasoning can exceed 120s on
        # number-dense questions).
        import time
        max_retries = 3
        last_error: Optional[Exception] = None
        default_timeout = 120 if self.thinking else 45
        request_timeout = int(os.getenv("REQUEST_TIMEOUT", str(default_timeout)))

        for attempt in range(max_retries):
            try:
                response = requests.post(
                    f"{self.api_base}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=request_timeout
                )

                response.raise_for_status()
                data = response.json()

                # Extract answer and token counts (OpenAI compatible format)
                choices = data.get("choices", [])
                answer = (
                    choices[0].get("message", {}).get("content", "").strip()
                    if choices else ""
                )
                usage = data.get("usage", {})

                prompt_tokens = usage.get("prompt_tokens", 0)
                completion_tokens = usage.get("completion_tokens", 0)
                total_tokens = usage.get(
                    "total_tokens", prompt_tokens + completion_tokens
                )

                logger.debug(
                    f"Qwen response: answer={answer}, tokens={total_tokens}"
                )

                return QwenResponse(
                    answer=answer,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens
                )

            except requests.exceptions.RequestException as e:
                last_error = e
                if attempt < max_retries - 1:
                    backoff = 2 ** attempt  # 1s, 2s, 4s
                    logger.warning(
                        f"API call failed (attempt {attempt + 1}/{max_retries}), "
                        f"retrying in {backoff}s: {e}"
                    )
                    time.sleep(backoff)
                else:
                    logger.error(f"Qwen API call failed after {max_retries} retries: {e}")

        raise ValueError(f"API call failed after {max_retries} retries: {last_error}")

    def judge_option(
        self,
        question: str,
        option: str,
        chunks: List[str]
    ) -> Tuple[bool, QwenResponse]:
        """
        Judge a single option as correct/incorrect with majority voting.

        Samples self.n_samples times (high temperature for diversity) and
        takes the majority vote. Token counts are accumulated across samples.

        Args:
            question: The question text
            option: Single option text to judge
            chunks: Evidence chunks

        Returns:
            Tuple of (is_correct, response_with_accumulated_tokens).
            The returned response.answer is the majority-voted raw label.
        """
        prompt = self.build_prompt(question, [option], chunks, judgment_mode=True)

        votes: List[bool] = []
        total_prompt = 0
        total_completion = 0
        last_raw = ""

        for _ in range(max(1, self.n_samples)):
            temp = self.sample_temperature if self.n_samples > 1 else 0.1
            resp = self.call_api(prompt, max_tokens=10, temperature=temp)
            total_prompt += resp.prompt_tokens
            total_completion += resp.completion_tokens
            last_raw = resp.answer
            votes.append(self._parse_yes_no(resp.answer))

        is_correct = sum(votes) > len(votes) / 2  # majority

        logger.debug(
            f"Judge: '{option[:30]}...' votes={votes} -> {is_correct} "
            f"(tokens={total_prompt + total_completion})"
        )

        resp = QwenResponse(
            answer="正确" if is_correct else "错误",
            prompt_tokens=total_prompt,
            completion_tokens=total_completion,
            total_tokens=total_prompt + total_completion,
        )
        return is_correct, resp

    @staticmethod
    def _parse_yes_no(raw: str) -> bool:
        """
        Parse a yes/no judgment from raw model output.

        Checks negative markers first so "不正确" parses as False.

        Args:
            raw: Raw model output (e.g. "正确", "错误", "不正确")

        Returns:
            True if positive (correct), False otherwise
        """
        text = raw.strip()
        negative_markers = ["错误", "不正确", "否", "不符", "不成立", "错"]
        if any(m in text for m in negative_markers):
            return False
        positive_markers = ["正确", "是", "符合", "成立", "对"]
        return any(m in text for m in positive_markers)

    def answer_calculation(
        self,
        question: str,
        options: List[str],
        chunks: List[str]
    ) -> QwenResponse:
        """
        Answer a calculation question via code execution (2-step pipeline).

        Step 1: model extracts each product's formula + parameters from the
            evidence as a Python arithmetic expression.
        Step 2: safe_eval executes the expressions precisely (no LLM
            arithmetic errors).
        Step 3: model selects the option matching the computed results.

        Falls back to a normal single-call answer if extraction or execution
        fails, so a calc-pipeline hiccup never loses a question.

        Token counts accumulate from real API responses.

        Args:
            question: Question text
            options: List of option texts
            chunks: Evidence chunks

        Returns:
            QwenResponse with final answer and accurate token counts
        """
        from agent.calc import evaluate_calc_map, format_results, CalcError

        # Step 1: extract formulas as Python expressions
        extract_prompt = self.build_calc_extract_prompt(question, chunks)
        total_prompt = 0
        total_completion = 0

        try:
            resp1 = self.call_api(extract_prompt, max_tokens=300, temperature=0.1)
            total_prompt += resp1.prompt_tokens
            total_completion += resp1.completion_tokens

            # Step 2: execute expressions
            results = evaluate_calc_map(resp1.answer)
            if not results:
                raise CalcError("no expressions evaluated")

            computed_text = format_results(results)
            logger.info(f"Calc results: {computed_text}")

            # Step 3: select matching option
            select_prompt = self.build_calc_select_prompt(
                question, options, computed_text
            )
            resp2 = self.call_api(select_prompt, max_tokens=20, temperature=0.1)
            total_prompt += resp2.prompt_tokens
            total_completion += resp2.completion_tokens

            answer = self._normalize_answer(resp2.answer, multi_choice=False)

            # Safeguard: if calc selected an "escape" option (无法确定/以上都不对),
            # the formula extraction was likely incomplete. Fall back to direct
            # answer, since these exams rarely have escape options as correct
            # when the question provides the needed parameters.
            if answer and self._is_escape_option(answer, options):
                logger.warning(
                    f"Calc selected escape option {answer}, falling back to direct"
                )
                raise CalcError("escape option selected")

            if not answer:
                answer = "A"

            return QwenResponse(
                answer=answer,
                prompt_tokens=total_prompt,
                completion_tokens=total_completion,
                total_tokens=total_prompt + total_completion,
            )

        except (CalcError, Exception) as e:
            # Fallback: normal single-call answer
            logger.warning(
                f"Calc pipeline failed ({e}), falling back to direct answer"
            )
            prompt = self.build_prompt(question, options, chunks, multi_choice=False)
            resp = self.call_api(prompt, max_tokens=20, temperature=0.1)
            total_prompt += resp.prompt_tokens
            total_completion += resp.completion_tokens
            answer = self._normalize_answer(resp.answer, multi_choice=False) or "A"
            return QwenResponse(
                answer=answer,
                prompt_tokens=total_prompt,
                completion_tokens=total_completion,
                total_tokens=total_prompt + total_completion,
            )

    @staticmethod
    def _is_escape_option(answer: str, options: List[str]) -> bool:
        """
        Check if the selected option is an "escape" answer.

        Escape options (无法确定/以上都不对/不确定) usually indicate the model
        gave up — often wrong when the question provides the needed info.

        Args:
            answer: Selected answer letter (e.g. "D")
            options: List of option texts

        Returns:
            True if the selected option is an escape-type answer
        """
        if not answer or not options:
            return False
        idx = ord(answer) - 65  # A=0, B=1, ...
        if idx < 0 or idx >= len(options):
            return False
        text = options[idx]
        escape_markers = ("无法确定", "无法判断", "不确定", "以上都不对",
                          "以上均不", "不能确定", "无从判断")
        return any(m in text for m in escape_markers)

    def expand_query(self, query: str, n: int = 2) -> List[str]:
        """
        Rewrite a retrieval query into n reformulations for multi-query
        retrieval. Different phrasings surface evidence that a single query
        misses (paraphrase, synonym, entity/number focus) — pure recall
        improvement, token-neutral (retrieval is not counted in answer tokens).

        Compliant: rewrites are Qwen-generated recall queries (the rule forbids
        only NON-Qwen recall).

        Args:
            query: Original query (question, or question+option)
            n: Number of reformulations

        Returns:
            List of variant query strings (may be fewer than n on parse failure)
        """
        prompt = (
            f"将以下检索查询改写成{n}个不同的变体，用于在金融文档中召回相关证据。"
            f"换不同措辞、同义词，聚焦关键实体/数字/条款名。每行一个变体，只输出变体：\n{query}"
        )
        saved = self.thinking
        self.thinking = False
        try:
            resp = self.call_api(prompt, max_tokens=200, temperature=0.6)
        except Exception as e:
            logger.debug(f"expand_query failed: {e}")
            return []
        finally:
            self.thinking = saved
        lines = [ln.strip(" 0123456789.-、）)") for ln in resp.answer.splitlines()]
        variants = [ln for ln in lines if 5 < len(ln) < 200][:n]
        logger.debug(f"expand_query({query[:30]}...) -> {variants}")
        return variants

    def answer_question(
        self,
        question: str,
        options: List[str],
        chunks: List[str],
        multi_choice: bool = False,
        per_option_evidence: Optional[List[List[str]]] = None,
        max_evidence: int = 5
    ) -> QwenResponse:
        """
        Answer question with evidence.

        Strategy depends on thinking mode:
        - thinking ON (recommended): single API call per question with deep
          reasoning. Multi-choice uses whole-set output — the model reasons
          through ALL options in one coherent trace and outputs the exact set,
          which is ideal for exact-match scoring and ~6x cheaper than per-option
          with thinking.
        - thinking OFF: multi-choice uses per-option yes/no judgment (sampling)
          for recall; single uses sampling + vote.

        Token counts are accumulated from real API responses (no estimates).

        Args:
            question: The question text
            options: List of option texts (A, B, C, D)
            chunks: Global evidence chunks
            multi_choice: If True, treat as multi-choice
            per_option_evidence: Per-option targeted evidence (thinking-OFF path)

        Returns:
            QwenResponse with final answer and accurate token counts
        """
        if self.thinking:
            return self._answer_with_thinking(
                question, options, chunks, multi_choice, max_evidence
            )

        if multi_choice:
            correct_letters: List[str] = []
            total_prompt = 0
            total_completion = 0

            for i, option in enumerate(options):
                # Use per-option targeted evidence if available, else global
                if per_option_evidence and i < len(per_option_evidence):
                    ev = per_option_evidence[i]
                else:
                    ev = chunks
                is_correct, resp = self.judge_option(question, option, ev)
                total_prompt += resp.prompt_tokens
                total_completion += resp.completion_tokens
                if is_correct:
                    correct_letters.append(chr(65 + i))

            final_answer = "".join(sorted(set(correct_letters)))
            if not final_answer:
                final_answer = "A"  # never leave empty

            return QwenResponse(
                answer=final_answer,
                prompt_tokens=total_prompt,
                completion_tokens=total_completion,
                total_tokens=total_prompt + total_completion,
            )

        # Single-choice / tf: sample and vote
        prompt = self.build_prompt(question, options, chunks, multi_choice=False)
        votes: List[str] = []
        total_prompt = 0
        total_completion = 0

        for _ in range(max(1, self.n_samples)):
            temp = self.sample_temperature if self.n_samples > 1 else 0.1
            resp = self.call_api(prompt, max_tokens=20, temperature=temp)
            total_prompt += resp.prompt_tokens
            total_completion += resp.completion_tokens
            normalized = self._normalize_answer(resp.answer, multi_choice=False)
            if normalized:
                votes.append(normalized)

        # Majority vote
        if votes:
            from collections import Counter
            answer = Counter(votes).most_common(1)[0][0]
        else:
            answer = "A"

        return QwenResponse(
            answer=answer,
            prompt_tokens=total_prompt,
            completion_tokens=total_completion,
            total_tokens=total_prompt + total_completion,
        )

    def _answer_with_thinking(
        self,
        question: str,
        options: List[str],
        chunks: List[str],
        multi_choice: bool,
        max_evidence: int = 5
    ) -> QwenResponse:
        """
        Answer with thinking enabled — one deep-reasoning call per question.

        Multi-choice uses whole-set output: the model reasons through all
        options in a single coherent trace and outputs the exact correct set.
        This is ideal for exact-match multi-choice scoring.

        Args:
            question: Question text
            options: Option texts
            chunks: Evidence chunks
            multi_choice: If True, prompt for multiple letters
            max_evidence: Max evidence chunks to include in prompt

        Returns:
            QwenResponse with final answer and accurate token counts
        """
        prompt = self.build_prompt(
            question, options, chunks,
            multi_choice=multi_choice, max_evidence=max_evidence
        )
        # Thinking needs generous max_tokens for the reasoning trace
        max_tok = 4000
        n = int(os.getenv("SELF_CONSISTENCY_N", "1"))

        if n <= 1:
            resp = self.call_api(prompt, max_tokens=max_tok, temperature=0.1)
            answer = self._normalize_answer(resp.answer, multi_choice=multi_choice)
            if not answer:
                answer = "A"
            return QwenResponse(
                answer=answer,
                prompt_tokens=resp.prompt_tokens,
                completion_tokens=resp.completion_tokens,
                total_tokens=resp.total_tokens,
            )

        # Self-consistency: N samples at temp 0.5, majority vote. This path is
        # only reached for cheap fallback single-choice questions (full-doc uses
        # answer_fulldoc), so voting here is an affordable accuracy boost.
        from collections import Counter
        votes: List[str] = []
        total_p = 0
        total_c = 0
        for _ in range(n):
            resp = self.call_api(prompt, max_tokens=max_tok, temperature=0.5)
            total_p += resp.prompt_tokens
            total_c += resp.completion_tokens
            norm = self._normalize_answer(resp.answer, multi_choice=multi_choice)
            if norm:
                votes.append(norm)
        answer = Counter(votes).most_common(1)[0][0] if votes else "A"
        logger.debug(f"Self-consistency votes={votes} -> {answer}")
        return QwenResponse(
            answer=answer,
            prompt_tokens=total_p,
            completion_tokens=total_c,
            total_tokens=total_p + total_c,
        )

    def answer_fulldoc(
        self,
        question: str,
        options: List[str],
        doc_texts: List[tuple],
        multi_choice: bool = False,
        hint_chunks: Optional[List[str]] = None
    ) -> QwenResponse:
        """
        Answer using WHOLE referenced documents (long-context full-doc path).

        One deep-reasoning call (thinking ON) over the full document text.
        The model reads the entire referenced document and reasons to the
        answer, so evidence anywhere in the doc is reachable — this fixes the
        chunk-retrieval recall loss that caused multi-choice collapse. With
        complete context the model is more confident, reducing the uncertain-A
        bias seen under incomplete chunked evidence.

        hint_chunks prepends semantically-retrieved top chunks to address
        lost-in-the-middle for large docs.

        Args:
            question: Question text
            options: Option texts
            doc_texts: List of (doc_id, full_text) tuples
            multi_choice: If True, prompt for multiple letters
            hint_chunks: Optional semantic top-k chunks prepended as hints

        Returns:
            QwenResponse with final answer and accurate token counts
        """
        # Full-doc path always uses thinking — complete context makes deep
        # reasoning reliable and worth the tokens (accuracy dominates score).
        self.thinking = True
        prompt = self.build_fulldoc_prompt(
            question, options, doc_texts,
            multi_choice=multi_choice, hint_chunks=hint_chunks
        )
        # Generous max_tokens for the reasoning trace over long context
        resp = self.call_api(prompt, max_tokens=4000, temperature=0.1)
        answer = self._normalize_answer(resp.answer, multi_choice=multi_choice)
        if not answer:
            answer = "A"
        return QwenResponse(
            answer=answer,
            prompt_tokens=resp.prompt_tokens,
            completion_tokens=resp.completion_tokens,
            total_tokens=resp.total_tokens,
        )

    def answer_fulldoc_sc(
        self,
        question: str,
        options: List[str],
        doc_texts: List[tuple],
        multi_choice: bool = False,
        hint_chunks: Optional[List[str]] = None
    ) -> QwenResponse:
        """
        Adaptive self-consistency over whole referenced documents.

        Samples TWICE (temperature 0.6, thinking ON). If the two normalized
        answers agree, returns immediately — confident questions pay only 2x
        and the agreement itself is a stronger signal than a single sample.
        If they disagree AND the SC token budget still has room, samples a
        THIRD time and takes the majority (single = mode of 3; multi =
        per-option letter present in >=2 of 3). This 3rd call is the ONLY
        point where self-consistency actually moves an answer, so tokens are
        spent here and nowhere else. When the budget is exhausted, falls back
        to the first sample — still a valid thinking-ON answer, just not
        tie-broken.

        Budget guard: self._sc_total accumulates every token this method
        spends; a 3rd call is skipped once it would cross SC_TOKEN_CAP, so
        the whole run (SC + fallback) stays under the 5M scoring ceiling.

        Args:
            question: Question text
            options: Option texts
            doc_texts: List of (doc_id, full_text) tuples
            multi_choice: If True, prompt for multiple letters
            hint_chunks: Optional semantic top-k chunks prepended as hints

        Returns:
            QwenResponse with majority answer and accumulated token counts
        """
        self.thinking = True
        prompt = self.build_fulldoc_prompt(
            question, options, doc_texts,
            multi_choice=multi_choice, hint_chunks=hint_chunks
        )
        cap = int(os.getenv("SC_TOKEN_CAP", "4500000"))
        max_tok = 4000
        temp = self.sample_temperature  # 0.6 — diverse sampling for SC

        # Two base samples
        r1 = self.call_api(prompt, max_tokens=max_tok, temperature=temp)
        r2 = self.call_api(prompt, max_tokens=max_tok, temperature=temp)
        self._sc_total += r1.total_tokens + r2.total_tokens
        a1 = self._normalize_answer(r1.answer, multi_choice) or "A"
        a2 = self._normalize_answer(r2.answer, multi_choice) or "A"

        resps = [r1, r2]
        if a1 == a2:
            chosen = a1
        else:
            # Disagreement — a 3rd sample resolves it via majority, but only
            # if the budget still has room for one more ~full-doc call.
            est = max(r1.total_tokens, r2.total_tokens)
            if self._sc_total + est < cap:
                r3 = self.call_api(prompt, max_tokens=max_tok, temperature=temp)
                self._sc_total += r3.total_tokens
                resps.append(r3)
                a3 = self._normalize_answer(r3.answer, multi_choice) or "A"
                chosen = self._majority3(a1, a2, a3, multi_choice)
            else:
                logger.info(
                    f"SC tiebreak budget hit ({self._sc_total} >= {cap}); "
                    f"using first sample"
                )
                chosen = a1

        total_p = sum(r.prompt_tokens for r in resps)
        total_c = sum(r.completion_tokens for r in resps)
        logger.info(
            f"fulldoc_sc: samples={len(resps)} a1={a1} a2={a2} -> {chosen} "
            f"(sc_total={self._sc_total})"
        )
        return QwenResponse(
            answer=chosen,
            prompt_tokens=total_p,
            completion_tokens=total_c,
            total_tokens=total_p + total_c,
        )

    @staticmethod
    def _majority3(a1: str, a2: str, a3: str, multi_choice: bool) -> str:
        """
        Resolve three sampled answers to a majority answer.

        Single-choice: mode of the three letters (>=2 agree).
        Multi-choice: per-option — a letter is included iff it appears in
        >=2 of the 3 sampled sets. This handles the all-different case
        (no exact-set majority) gracefully. Falls back to a1 if empty.

        Args:
            a1, a2, a3: Three normalized answer strings
            multi_choice: If True, treat as letter-sets

        Returns:
            Majority-resolved answer string
        """
        from collections import Counter

        if not multi_choice:
            return Counter([a1, a2, a3]).most_common(1)[0][0]

        sets = [set(a1), set(a2), set(a3)]
        all_letters = set().union(*sets)
        chosen = sorted(
            L for L in all_letters if sum(1 for s in sets if L in s) >= 2
        )
        return "".join(chosen) if chosen else a1

    @staticmethod
    def _normalize_answer(raw: str, multi_choice: bool) -> str:
        """
        Normalize model output to a clean answer string.

        Extracts uppercase option letters (A-Z) from the raw response.
        - Multi-choice: sorted unique letters, e.g. "AC" -> "AC"
        - Single-choice: first letter found, e.g. "答案是B" -> "B"

        Args:
            raw: Raw model output
            multi_choice: If True, keep all letters; else keep only first

        Returns:
            Clean answer string of uppercase letters
        """
        if not raw:
            return ""
        letters = sorted(set(ch.upper() for ch in raw if ch.upper() in "ABCDEF"))
        if not letters:
            return ""
        if multi_choice:
            return "".join(letters)
        return letters[0]


# Singleton instance
_client: Optional[QwenClient] = None


def get_client() -> QwenClient:
    """Get or create Qwen client singleton"""
    global _client
    if _client is None:
        _client = QwenClient()
    return _client
from __future__ import annotations

import random
from module.base.decorator import run_once
from tasks.Exploration.assets import ExplorationAssets
from tasks.GlobalGame.assets import GlobalGameAssets

"""GameUi 导航运行时。"""

import heapq
import inspect
import time
from pathlib import Path
from time import sleep

from module.atom.click import RuleClick
from module.atom.gif import RuleGif
from module.atom.image import RuleImage
from module.atom.list import RuleList
from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.exception import GamePageUnknownError, GameNotRunningError
from module.logger import logger
from tasks.ActivityShikigami.assets import ActivityShikigamiAssets
from tasks.GameUi.action import ActionSequence, ConditionalAction
from tasks.GameUi.assets import GameUiAssets
from tasks.GameUi.common import infer_tasks_category_from_parts, infer_tasks_category_from_path
from tasks.GameUi.matcher import collect_rule_images
from tasks.GameUi.chess_battle import ChessBattleNavigationMixin
from tasks.GameUi.page_definition import Page, Transition, sort_pages_by_priority
from tasks.GameUi.registry import PageRegistry
from tasks.GameUi.session import NavigatorSession
from tasks.SixRealms.assets import SixRealmsAssets
from tasks.base_task import BaseTask


class GameUi(ChessBattleNavigationMixin, BaseTask, GameUiAssets):
    """页面识别、导航与未知页恢复的统一入口。"""

    REPEATED_TRANSITION_FAILURE_THRESHOLD = 3

    O_ANDROID_EXIT_PROMPT = RuleOcr(
        roi=(280, 220, 720, 240), area=(280, 220, 720, 240),
        mode="Full", method="Default", keyword="退出", name="android_exit_prompt",
    )
    O_ANDROID_EXIT_CANCEL = RuleOcr(
        roi=(280, 350, 720, 180), area=(280, 350, 720, 180),
        mode="Full", method="Default", keyword="取消", name="android_exit_cancel",
    )
    O_IN_GAME_EXIT_CONFIRM = RuleOcr(
        roi=(280, 350, 720, 180), area=(280, 350, 720, 180),
        mode="Full", method="Default", keyword="确认", name="in_game_exit_confirm",
    )
    O_IN_GAME_EXIT_OK = RuleOcr(
        roi=(280, 350, 720, 180), area=(280, 350, 720, 180),
        mode="Full", method="Default", keyword="确定", name="in_game_exit_ok",
    )
    O_AP_SUPPLY_TITLE = RuleOcr(
        roi=(360, 50, 560, 110), area=(360, 50, 560, 110),
        mode="Single", method="Default", keyword="", name="ap_supply_title",
    )
    O_WANTED_INVITE_PROMPT = RuleOcr(
        roi=(340, 160, 560, 440), area=(340, 160, 560, 440),
        mode="Full", method="Default", keyword="", name="wanted_invite_prompt",
    )

    O_ANDROID_GRAPHICS_CONTINUE = RuleOcr(
        roi=(532, 459, 211, 38), area=(532, 459, 211, 38),
        mode="Full", method="Default", keyword="点击任意位置继续", name="android_graphics_continue",
    )
    O_ANDROID_GRAPHICS_NOTICE = RuleOcr(
        roi=(445, 290, 409, 100), area=(445, 290, 409, 100),
        mode="Full", method="Default", keyword="", name="android_graphics_notice",
    )
    C_ANDROID_GRAPHICS_CONTINUE = RuleClick(
        roi_front=(620, 468, 40, 16), roi_back=(620, 468, 40, 16),
        name="android_graphics_continue",
    )

    # 全局未知页关闭动作，所有任务共享。
    DEFAULT_UNKNOWN_CLOSERS = [
        GlobalGameAssets.I_UI_BACK_RED,
        GlobalGameAssets.I_CHAT_CLOSE_BUTTON,
        ActivityShikigamiAssets.I_SKIP_BUTTON,
        GlobalGameAssets.I_UI_CONFIRM_SAMLL,
        GlobalGameAssets.I_UI_CONFIRM,
        ExplorationAssets.I_E_EXIT_CONFIRM,
        GameUiAssets.I_BACK_DAILY,
        GlobalGameAssets.I_UI_BACK_YELLOW,
        SixRealmsAssets.I_EXIT_SIXREALMS,
        GlobalGameAssets.I_UI_BACK_BLUE,
        GlobalGameAssets.I_UI_BACK_CIRCLE,
    ]

    def __init__(self, config, device):
        """初始化 GameUi 运行时。

        Args:
            config: 当前任务配置对象。
            device: 当前设备对象。
        """

        super().__init__(config, device)
        PageRegistry.load_all_pages()
        # 当前任务的导航 session，持有页面快照和运行期状态。
        self.navigator = NavigatorSession(task_category=self._infer_task_category())
        self.navigator.bootstrap(PageRegistry.all())

    def _infer_task_category(self) -> str:
        """根据当前任务模块路径推断任务分类。

        Returns:
            当前任务所属分类名。
        """

        module_parts = self.__class__.__module__.split(".")
        if "tasks" in module_parts:
            return infer_tasks_category_from_parts(
                module_parts,
                module_parts.index("tasks"),
                component_use_child=True,
            )

        # 调度器通过固定模块名 `script_task` 动态加载任务时，__module__ 无法反映真实路径，
        # 因此这里回退到类定义文件路径推断任务分类。
        try:
            class_file = Path(inspect.getfile(self.__class__)).resolve()
        except (TypeError, OSError):
            return "global"

        return infer_tasks_category_from_path(class_file, component_use_child=True)

    def _default_detect_categories(self) -> set[str]:
        """获取普通当前页识别时允许扫描的分类集合。"""

        return {"global", self.navigator.task_category}

    def _navigation_detect_categories(self, destination: Page) -> set[str]:
        """获取导航时用于识别当前页的分类集合。

        Args:
            destination: 目标页面。

        Returns:
            当前导航允许识别的页面分类集合。
        """

        return {"global", self.navigator.task_category, destination.category}

    def _navigation_graph_categories(self, destination: Page, current: Page | None) -> set[str]:
        """获取导航时允许参与建图的分类集合。

        Args:
            destination: 目标页面。
            current: 当前页面。

        Returns:
            当前导航允许参与路径规划的页面分类集合。
        """

        categories = {"global", destination.category}
        if current is not None:
            categories.add(current.category)
        return categories

    def _invoke_callable(self, target):
        """调用用户自定义动作函数。

        Args:
            target: 自定义可调用对象。

        Returns:
            调用结果。
        """

        try:
            signature = inspect.signature(target)
        except (TypeError, ValueError):
            return target(self)
        if len(signature.parameters) == 0:
            return target()
        return target(self)

    def match_page_once(self, page: Page) -> bool:
        """执行一次页面识别。

        Args:
            page: 待识别页面。

        Returns:
            单次识别是否成功。
        """

        if page.recognizer is None:
            return False
        return bool(page.recognizer.evaluate(self))

    def confirm_page(self, page: Page, skip_first_screenshot: bool = True) -> bool:
        """使用两帧稳定判定确认页面。

        Args:
            page: 待确认页面。
            skip_first_screenshot: 是否复用当前截图。

        Returns:
            两帧连续识别是否成功。
        """

        self.maybe_screenshot(skip_first_screenshot)
        if not self.match_page_once(page):
            return False
        self.screenshot()
        return self.match_page_once(page)

    def _detect_current_page(
        self,
        *,
        skip_first_screenshot: bool = True,
        categories: set[str] = None,
    ) -> Page | None:
        """在给定分类集合内识别当前页面。

        Args:
            skip_first_screenshot: 是否复用当前截图。
            categories: 允许参与识别的页面分类集合。

        Returns:
            稳定识别到的当前页面；识别失败时返回 `None`。
        """

        pages = self.navigator.all_pages(categories)
        return GameUi._detect_pages(self, pages, skip_first_screenshot=skip_first_screenshot)

    def _detect_current_page_with_fallback(
        self,
        *,
        skip_first_screenshot: bool = True,
        categories: set[str] = None,
        context: str = "current_page",
    ) -> Page | None:
        """先按作用域识别当前页面，失败后再回退到 session 全量页面。

        Args:
            skip_first_screenshot: 是否复用当前截图。
            categories: 第一轮识别允许参与的页面分类集合。
            context: 当前识别调用场景，用于日志输出。

        Returns:
            稳定识别到的当前页面；两轮识别都失败时返回 `None`。
        """

        page = self._detect_current_page(
            skip_first_screenshot=skip_first_screenshot,
            categories=categories,
        )
        if page is not None or not categories:
            return page

        sorted_categories = sorted(categories)
        page = GameUi._detect_pages(
            self,
            self.navigator.all_pages(),
            skip_first_screenshot=True,
        )
        if page is not None:
            logger.attr("UI", page.name)
            return page

        logger.warning(f"Page detect miss[{context}]: scoped={sorted_categories}")
        return None

    def _detect_pages(
        self,
        pages: list[Page],
        *,
        skip_first_screenshot: bool = True,
    ) -> Page | None:
        """在给定页面集合内识别当前页面。"""

        if not pages:
            return None

        self.maybe_screenshot(skip_first_screenshot)
        GameUi._prepare_page_rule_image_cache(self, pages)
        indexed_candidates = [(index, page) for index, page in enumerate(pages) if self.match_page_once(page)]
        if not indexed_candidates:
            return None

        self.screenshot()
        GameUi._prepare_page_rule_image_cache(self, [page for _, page in indexed_candidates])
        for page in sort_pages_by_priority(indexed_candidates):
            if self.match_page_once(page):
                self.navigator.current_page = page
                logger.attr("UI", page.name)
                return page
        return None

    def _prepare_page_rule_image_cache(self, pages: list[Page]) -> None:
        targets = []
        seen = set()
        for page in pages:
            if page.recognizer is None:
                continue
            for target in collect_rule_images(page.recognizer):
                cache_key = id(target)
                if cache_key in seen:
                    continue
                seen.add(cache_key)
                targets.append(target)
        if targets and hasattr(self, "prepare_appear_cache"):
            self.prepare_appear_cache(targets)

    @staticmethod
    def _action_name(action) -> str:
        """将动作对象转换为便于日志输出的名称。

        Args:
            action: 目标动作对象。

        Returns:
            动作名称字符串。
        """

        if isinstance(action, (RuleImage, RuleGif, RuleOcr, RuleList, RuleClick)):
            return action.name
        if isinstance(action, ConditionalAction):
            return f"ConditionalAction({GameUi._action_name(action.action)})"
        if isinstance(action, ActionSequence):
            return f"ActionSequence[{len(action.actions)}]"
        if callable(action):
            return str(getattr(action, "__name__", action.__class__.__name__))
        return repr(action)

    def _execute_action(self, action, *, interval: float | None = None, skip_first_screenshot: bool = True) -> bool:
        """统一执行动作对象。

        Args:
            action: 待执行动作。
            interval: 点击间隔。
            skip_first_screenshot: 是否复用当前截图。

        Returns:
            动作是否成功执行。
        """

        self.maybe_screenshot(skip_first_screenshot)

        if isinstance(action, ConditionalAction):
            if not action.condition.evaluate(self):
                return False
            return self._execute_action(action.action, interval=interval, skip_first_screenshot=False)

        if isinstance(action, ActionSequence):
            if not action.actions:
                return False
            results = [
                self._execute_action(item, interval=interval, skip_first_screenshot=(index == 0 and skip_first_screenshot))
                for index, item in enumerate(action.actions)
            ]
            if action.success_index < len(results):
                return results[action.success_index]
            return any(results)

        if isinstance(action, (list, tuple)):
            return self._execute_action(
                ActionSequence(tuple(action)),
                interval=interval,
                skip_first_screenshot=skip_first_screenshot,
            )

        if callable(action) and not isinstance(action, (RuleImage, RuleGif, RuleOcr, RuleList, RuleClick)):
            result = self._invoke_callable(action)
            if isinstance(result, bool):
                return result
            if result is None:
                return False
            return self._execute_action(result, interval=interval, skip_first_screenshot=False)

        if isinstance(action, RuleList):
            return self.list_appear_click(action, interval=interval or 0.8)
        if isinstance(action, (RuleImage, RuleGif)):
            return self.appear_then_click(action, interval=interval)
        if isinstance(action, RuleOcr):
            return self.ocr_appear_click(action, interval=interval)
        if isinstance(action, RuleClick):
            if interval is not None:
                return self.click(action, interval=interval)
            x, y = action.coord()
            self.device.click(x=x, y=y, control_name=action.name)
            return True
        return False

    def _run_hooks(self, hooks: list, *, interval: float = 0.6) -> None:
        """按顺序执行 hook 列表。

        Args:
            hooks: 待执行的 hook 列表。
            interval: hook 点击间隔。
        """

        for index, hook in enumerate(hooks):
            self._execute_action(hook, interval=interval, skip_first_screenshot=(index == 0))

    def _mark_page_entered(self, page: Page) -> None:
        """记录最近一次已触发进入成功 hook 的页面。

        Args:
            page: 当前已进入的页面。
        """

        self.navigator.last_enter_success_page_key = page.key

    def _run_enter_success_hooks_if_needed(self, page: Page) -> None:
        """仅在页面变化时触发进入成功 hook。

        Args:
            page: 当前页面。
        """

        if self.navigator.last_enter_success_page_key == page.key:
            return
        self._run_hooks(page.on_enter_success)
        self._mark_page_entered(page)

    def _allowed_pages_for_navigation(self, destination: Page, current: Page | None) -> dict[str, Page]:
        """构建本轮导航允许访问的页面集合。

        Args:
            destination: 目标页面。
            current: 当前页面。

        Returns:
            以页面 key 为索引的允许页面字典。
        """
        categories = self._navigation_graph_categories(destination, current)
        categories.add(self.navigator.task_category)
        pages = {page.key: page for page in self.navigator.all_pages(categories)}
        if current is not None:
            pages[current.key] = current
        pages[destination.key] = destination
        return pages

    def _build_path(self, current: Page, destination: Page) -> list[Transition]:
        """在允许页面集合内构建最小代价路径。

        Args:
            current: 当前页面。
            destination: 目标页面。

        Returns:
            最优路径的边列表；无法构建路径时返回 `None`。
        """

        if current == destination:
            return []

        allowed_pages = self._allowed_pages_for_navigation(destination, current)
        if destination.key not in allowed_pages:
            return None

        queue: list[tuple[float, int, str]] = [(0.0, 0, current.key)]
        best_cost: dict[str, float] = {current.key: 0.0}
        previous: dict[str, tuple[str, Transition]] = {}
        sequence = 0

        while queue:
            cost, _, page_key = heapq.heappop(queue)
            if cost > best_cost.get(page_key, float("inf")):
                continue
            if page_key == destination.key:
                break

            page = allowed_pages[page_key]
            for transition in page.transitions:
                next_page = transition.destination
                if next_page.key not in allowed_pages:
                    continue
                next_cost = cost + next_page.cost + transition.cost + self.navigator.penalty_of(transition)
                if next_cost >= best_cost.get(next_page.key, float("inf")):
                    continue
                best_cost[next_page.key] = next_cost
                previous[next_page.key] = (page_key, transition)
                sequence += 1
                heapq.heappush(queue, (next_cost, sequence, next_page.key))

        if destination.key not in previous:
            return None

        path: list[Transition] = []
        node_key = destination.key
        while node_key != current.key:
            prev_key, transition = previous[node_key]
            path.append(transition)
            node_key = prev_key
        path.reverse()
        return path

    def _refresh_current_page(self, destination: Page, skip_first_screenshot: bool) -> Page | None:
        """优先确认缓存当前页，失败后再执行作用域识别与全量兜底。

        Args:
            destination: 当前导航目标页面。
            skip_first_screenshot: 是否复用当前截图。

        Returns:
            当前稳定页面；无法识别时返回 `None`。
        """

        current = self.navigator.current_page
        if current is not None and self.confirm_page(current, skip_first_screenshot=skip_first_screenshot):
            return current
        return self._detect_current_page_with_fallback(
            skip_first_screenshot=skip_first_screenshot,
            categories=self._navigation_detect_categories(destination),
            context="goto_page",
        )

    def _wait_for_destination(self, destination: Page, timeout: float = 4.0) -> bool:
        """等待下一页面稳定出现。

        Args:
            destination: 目标页面。
            timeout: 等待超时时间。

        Returns:
            是否在超时前稳定识别到目标页面。
        """

        timer = Timer(timeout).start()
        while not timer.reached():
            if self.confirm_page(destination, skip_first_screenshot=False):
                self.navigator.current_page = destination
                return True
        return False

    def _execute_transition(self, transition: Transition) -> bool:
        """执行一条导航边。

        Args:
            transition: 待执行的页面边。

        Returns:
            是否成功到达边的终点页面。
        """

        source = transition.source
        destination = transition.destination

        logger.info(f"Page switch: {source} -> {destination}")

        action_timer = Timer(6.0).start()
        action_done = False
        while not action_timer.reached():
            if self._execute_action(transition.action, interval=0.8, skip_first_screenshot=False):
                action_done = True
                break

        # 町中入口图标可能因动画或皮肤变化无法通过模板识别。只有在
        # 重新确认当前页仍为 town，且目标动作具有固定图标区域时，
        # 才机械点击一次 roi_front 中心作为保底。
        if (
            not action_done
            and source.key == "page_town"
            and isinstance(transition.action, (RuleImage, RuleGif))
            and self.confirm_page(source, skip_first_screenshot=False)
        ):
            x, y, width, height = transition.action.roi_front
            click_x = x + width // 2
            click_y = y + height // 2
            logger.warning(
                "Town target was not recognized; use one fixed-position "
                f"fallback click: action={self._action_name(transition.action)}, "
                f"position=({click_x}, {click_y})"
            )
            self.device.click(
                x=click_x,
                y=click_y,
                control_name=(
                    f"TOWN_FALLBACK_{self._action_name(transition.action)}"
                ),
            )
            action_done = True

        if not action_done:
            self._run_hooks(source.on_leave_failure)
            self._run_hooks(transition.on_leave_failure)
            self._run_hooks(destination.on_enter_failure)
            self._run_hooks(transition.on_enter_failure)
            penalty = self.navigator.add_penalty(transition)
            logger.warning(f"Transition failed before leaving {source}: {transition.key}, penalty={penalty:.1f}")
            self.navigator.current_page = self._detect_current_page_with_fallback(
                skip_first_screenshot=False,
                categories=self._navigation_detect_categories(destination),
            )
            return False

        if self._wait_for_destination(destination):
            self._run_hooks(source.on_leave_success)
            self._run_hooks(transition.on_leave_success)
            self._run_hooks(destination.on_enter_success)
            self._run_hooks(transition.on_enter_success)
            self._mark_page_entered(destination)
            logger.info(f"Page arrived {destination}")
            return True

        self._run_hooks(source.on_leave_failure)
        self._run_hooks(transition.on_leave_failure)
        self._run_hooks(destination.on_enter_failure)
        self._run_hooks(transition.on_enter_failure)
        penalty = self.navigator.add_penalty(transition)
        logger.warning(f"Transition cannot reach {destination}: {transition.key}, penalty={penalty:.1f}")
        self.navigator.current_page = self._detect_current_page_with_fallback(
            skip_first_screenshot=False,
            categories=self._navigation_detect_categories(destination),
        )
        return False

    def _collect_page_check_results(self, destination: Page) -> list[str]:
        """收集当前截图下所有命中的页面名称。

        Args:
            destination: 当前导航目标页面。

        Returns:
            当前截图命中的页面名称列表。
        """

        pages = self.navigator.all_pages(self._navigation_detect_categories(destination))
        self.screenshot()
        return [page.name for page in pages if self.match_page_once(page)]

    def _record_unknown_close_event(self, message: str) -> None:
        """记录未知页关闭历史。

        Args:
            message: 本次关闭尝试的结果描述。
        """

        self.navigator.unknown_close_history.append(message)
        self.navigator.unknown_close_history = self.navigator.unknown_close_history[-10:]

    def _log_navigation_timeout(
        self,
        destination: Page,
        last_path_signature: tuple[str, str] | None = None,
        repeated_failure_transition_key: str | None = None,
        repeated_failure_count: int = 0,
        last_repeated_failure_close_result: str | None = None,
    ) -> None:
        """输出导航超时诊断日志。

        Args:
            destination: 当前导航目标页面。
            last_path_signature: 最近一次成功构建的路径签名。
            repeated_failure_transition_key: 最近一次连续失败的边 key。
            repeated_failure_count: 当前连续失败次数。
            last_repeated_failure_close_result: 最近一次“三连失败后主动关闭”的结果摘要。
        """

        current = self.navigator.current_page.name if self.navigator.current_page else "None"
        allowed_categories = sorted(self._navigation_graph_categories(destination, self.navigator.current_page))
        penalties = {
            key: value
            for key, value in sorted(self.navigator.edge_penalties.items(), key=lambda item: item[0])
            if value > 0
        }
        check_results = self._collect_page_check_results(destination)
        logger.warning("Unknown ui page or navigation stalled")
        logger.warning(f"Current page: {current}")
        logger.warning(f"Target page: {destination.name}")
        logger.warning(f"Allowed categories: {allowed_categories}")
        logger.warning(f"Current task category: {self.navigator.task_category}")
        logger.warning(f"Current page checks: {check_results}")
        logger.warning(f"Last path signature: {last_path_signature}")
        logger.warning(
            "Repeated transition failure: "
            f"key={repeated_failure_transition_key}, count={repeated_failure_count}"
        )
        logger.warning(f"Last repeated-failure close result: {last_repeated_failure_close_result}")
        logger.warning(f"Edge penalties: {penalties}")
        logger.warning(f"Unknown close history: {self.navigator.unknown_close_history}")
        raise GamePageUnknownError(f"Cannot goto page[{destination}]")

    def get_current_page(self, skip_first_screenshot: bool = True, fallback: bool = False) -> Page | None:
        """获取当前稳定页面。

        Args:
            skip_first_screenshot: 是否复用当前截图。
            fallback: 是否回退至识别全部注册页面

        Returns:
            当前稳定识别到的页面；识别失败时返回 `None`。
        """

        if not fallback:
            return self._detect_current_page(
                skip_first_screenshot=skip_first_screenshot,
                categories=self._default_detect_categories()
            )
        return self._detect_current_page_with_fallback(
            skip_first_screenshot=skip_first_screenshot,
            categories=self._default_detect_categories(),
            context="get_current_page",
        )

    def pages_in_category(self, category: str) -> list[Page]:
        """读取当前 session 中指定分类下的所有页面副本。"""

        return self.navigator.all_pages({category})

    def detect_page_in(self, *targets: str | Page, include_global: bool = True) -> Page | None:
        """在指定分类或显式页面集合内识别当前页面。"""

        category_set = {target for target in targets if isinstance(target, str)}
        explicit_pages: list[Page] = []
        for target in targets:
            if not isinstance(target, Page):
                continue
            page = self.navigator.resolve_page(target)
            if page is None:
                continue
            explicit_pages.append(page)

        pages: list[Page] = []
        if category_set:
            if include_global:
                category_set.add("global")
            pages.extend(self.navigator.all_pages(category_set))
        elif not explicit_pages and include_global:
            pages.extend(self.navigator.all_pages({"global"}))

        if explicit_pages:
            existed = {page.key for page in pages}
            for page in explicit_pages:
                if page.key in existed:
                    continue
                pages.append(page)
                existed.add(page.key)

        return GameUi._detect_pages(self, pages, skip_first_screenshot=True)

    def _close_android_graphics_notice(self) -> bool:
        image = self.device.image
        continue_rule = self.O_ANDROID_GRAPHICS_CONTINUE
        continue_lines = continue_rule.detect_and_ocr(image, logDisplay=False)
        continue_text = "".join("".join(line.ocr_text.split()) for line in continue_lines)
        if continue_rule.keyword not in continue_text:
            return False

        notice_lines = self.O_ANDROID_GRAPHICS_NOTICE.detect_and_ocr(image, logDisplay=False)
        notice_text = "".join("".join(line.ocr_text.split()) for line in notice_lines)
        if not all(word in notice_text for word in ("设置", "音画", "画面")):
            return False
        return self.click(self.C_ANDROID_GRAPHICS_CONTINUE, interval=1.5)

    def _read_exit_prompt_text(self) -> str | None:
        image = getattr(self.device, 'image', None)
        if image is None or not hasattr(image, 'shape'):
            return None
        try:
            lines = self.O_ANDROID_EXIT_PROMPT.detect_and_ocr(image, logDisplay=False)
        except Exception:  # noqa: BLE001
            return None
        if not lines:
            return None
        return "".join("".join(str(getattr(line, 'ocr_text', '')).split()) for line in lines)

    def _is_false_positive_exit_prompt(self, text: str | None) -> bool:
        """避免「首领退治」等含单字「退」的业务文案被模糊 OCR 误判成安卓退出确认框。"""
        if not text:
            return False
        if "退出" in text or "离开游戏" in text:
            return False
        return True

    def _is_in_game_exit_prompt(self, text: str | None = None) -> bool:
        """区分「确认退出探索吗？」等游戏内退出确认框与「退出游戏」SDK 确认框。"""
        if text is None:
            text = GameUi._read_exit_prompt_text(self) or ""
        if not text or "游戏" in text:
            return False
        return any(token in text for token in (
            "退出探索", "退出探", "退出副本", "退出战斗", "退出挑战", "退出结界", "退出当前",
        ))

    @staticmethod
    def _is_netease_webview_overlay(image) -> bool:
        """极速像素预筛（<0.2ms）：检测网易内置 WebView 网页（如「第三方共享个人信息清单」）。

        特征（实测 2026-12-04 真机截图）：
        - 顶部红底横幅 (top_red >= 0.45，正样本 0.986 / 负样本 <= 0.069)
        - 右侧纯黑功能栏 (bar_black >= 0.70，正样本 0.984 / 负样本 <= 0.085)
        - 中部纯白正文区 (body_white >= 0.65，正样本 0.899 / 负样本 <= 0.004)
        """
        if image is None or not hasattr(image, 'shape') or len(image.shape) < 3:
            return False
        h, w = int(image.shape[0]), int(image.shape[1])
        if h < 620 or w < 1275:
            return False
        try:
            top = image[10:80, 200:1000]
            r = top[:, :, 0].astype(int)
            g = top[:, :, 1].astype(int)
            b = top[:, :, 2].astype(int)
            top_red = float(((r > 120) & ((r - g) > 40) & ((r - b) > 40)).mean())
            if top_red < 0.45:
                return False

            bar = image[100:600, 1235:1275]
            bar_black = float(((bar[:, :, 0] < 30) & (bar[:, :, 1] < 30) & (bar[:, :, 2] < 30)).mean())
            if bar_black < 0.70:
                return False

            body = image[180:550, 100:1150]
            body_white = float(((body[:, :, 0] > 235) & (body[:, :, 1] > 235) & (body[:, :, 2] > 235)).mean())
            return body_white >= 0.65
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _has_ap_supply_close_red_badge(image) -> bool:
        """极速像素预筛（<0.1ms）：检测「体力补给推荐」右上角红底白叉圆钮 (1188, 82)。

        实测 17 份真机截图：非该弹窗页面红像素占比均 <= 0.002，正样本为 0.453。
        用它前置过滤可把平时刷本/未知页排查的无效重型 ONNX OCR 降为 0，大幅省电降温。
        """
        if image is None or not hasattr(image, 'shape') or len(image.shape) < 3:
            return False
        h, w = int(image.shape[0]), int(image.shape[1])
        if h < 120 or w < 1210:
            return False
        try:
            patch = image[64:100, 1170:1206]
            r = patch[:, :, 0].astype(int)
            g = patch[:, :, 1].astype(int)
            b = patch[:, :, 2].astype(int)
            red_ratio = float(((r > 130) & ((r - g) > 45) & ((r - b) > 45)).mean())
            return red_ratio >= 0.15
        except Exception:  # noqa: BLE001
            return False

    def _is_collective_missions_modal(self, text: str | None) -> bool:
        """识别阴阳寮「集体任务」弹窗（含「首领退治」「今日已完成」「双倍奖励」等特征）。"""
        if not text:
            return False
        hits = sum(1 for tok in ("首领退治", "集体任务", "双倍奖励", "今日已完成", "今目已完成", "阴界之门", "进行中") if tok in text)
        return hits >= 2

    def _dismiss_wanted_invite_popup(self) -> bool:
        """未知页兜底处理好友悬赏封印协作邀请弹窗（防止模板因缩放/皮肤偏低漏检而卡死）。"""
        burst = getattr(self, '_burst', None)
        if callable(burst):
            try:
                if burst():
                    return True
            except Exception:  # noqa: BLE001
                pass
        image = getattr(self.device, 'image', None)
        if image is None or not hasattr(image, 'shape'):
            return False
        try:
            lines = self.O_WANTED_INVITE_PROMPT.detect_and_ocr(image, logDisplay=False) or []
        except Exception:  # noqa: BLE001
            return False
        joined = "".join("".join(str(getattr(line, 'ocr_text', '')).split()) for line in lines)
        if not joined:
            return False
        has_wanted = any(tok in joined for tok in ("悬赏封印", "悬赏任务", "悬赏协作", "悬赏"))
        has_invite = any(tok in joined for tok in ("协作", "邀请", "共同完成", "一起完成", "好友"))
        if not (has_wanted and has_invite):
            return False

        raw_policy = getattr(
            getattr(getattr(getattr(self, 'config', None), 'global_game', None), 'emergency', None),
            'friend_invitation',
            'reject',
        )
        policy = str(getattr(raw_policy, 'value', raw_policy) or 'reject').lower()
        accept = False
        if policy == 'accept':
            accept = True
        elif policy == 'only_jade':
            accept = '勾玉' in joined
        elif policy == 'jade_and_food':
            accept = any(tok in joined for tok in ('勾玉', '猫粮', '狗粮', '鱼干'))

        if accept:
            logger.info("Detected wanted quest invite modal via OCR; accepting at (874, 494)")
            self.device.click(874, 494, control_name="UI_WANTED_INVITE_ACCEPT")
            set_next = getattr(self, 'set_next_run', None)
            if callable(set_next):
                try:
                    from datetime import datetime
                    set_next(task='WantedQuests', target=datetime.now().replace(microsecond=0))
                except Exception:  # noqa: BLE001
                    pass
        elif policy == 'ignore':
            logger.info("Detected wanted quest invite modal via OCR; ignoring at (870, 104)")
            self.device.click(870, 104, control_name="UI_WANTED_INVITE_IGNORE")
        else:
            logger.info("Detected wanted quest invite modal via OCR; rejecting at (872, 586)")
            self.device.click(872, 586, control_name="UI_WANTED_INVITE_REJECT")
        self._record_unknown_close_event("wanted_invite_ocr")
        time.sleep(0.8)
        return True

    def close_unknown_pages(self, skip_first_screenshot: bool = True, allow_ai: bool = True) -> bool:
        """尝试关闭未知页面。

        Args:
            skip_first_screenshot: 是否复用当前截图。
            allow_ai: 是否允许复用已验证的 AI 模板；AI 接管期间应关闭以避免递归。

        Returns:
            是否成功触发某个关闭动作。
        """

        self.maybe_screenshot(skip_first_screenshot)

        # 客户端掉回登录态（掉线/被顶号）时页面上的标志全部不可信，点关闭动作
        # 没有意义，交回 Restart 处理（登录流程会关掉弹窗）
        if self.device.app_lost_login():
            raise GameNotRunningError('Client dropped back to login')

        # Android Back at the courtyard opens the SDK exit dialog. Guard it before generic closers.
        # 但游戏内二级界面（如探索章节）按返回会弹出「确认退出探索吗？」，必须点「确认」才能退回，
        # 绝不能误判成退出游戏而狂点「取消」陷入死循环。
        # 实测 2026-11-28：集体任务里的「首领退治」曾被模糊 OCR 命中 keyword="退出"，
        # 必须二次校验文本确实含「退出」/「离开游戏」；若是集体任务弹窗直接点右上角 X 关闭。
        if not self.device.is_desktop and self.ocr_appear(self.O_ANDROID_EXIT_PROMPT):
            prompt_text = GameUi._read_exit_prompt_text(self)
            if GameUi._is_collective_missions_modal(self, prompt_text):
                logger.info("Detected collective missions modal; tapping top-right close X (1166, 121)")
                self.device.click(1166, 121, control_name="UI_COLLECTIVE_MODAL_CLOSE")
                self._record_unknown_close_event("collective_modal_close")
                time.sleep(0.8)
                return True
            if not GameUi._is_false_positive_exit_prompt(self, prompt_text):
                if GameUi._is_in_game_exit_prompt(self, prompt_text):
                    clicked = self.ocr_appear_click(self.O_IN_GAME_EXIT_CONFIRM, interval=1.5)
                    if not clicked:
                        clicked = self.ocr_appear_click(self.O_IN_GAME_EXIT_OK, interval=1.5)
                    if not clicked:
                        return False
                    logger.info("Confirmed in-game exit prompt to leave sub-scene")
                    self._record_unknown_close_event("in_game_exit_confirm")
                    time.sleep(0.8)
                    return True
                if not self.ocr_appear_click(self.O_ANDROID_EXIT_CANCEL, interval=1.5):
                    return False
                logger.info("Cancelled Android game exit confirmation")
                self._record_unknown_close_event("android_exit_cancel")
                time.sleep(0.8)
                return True

        # 实测 2026-12-04：误点进入网易内置 WebView（如「第三方共享个人信息清单」），
        # 用极速像素预筛秒判并点击右侧黑栏最下方退出按钮 (1253, 680) 回到游戏。
        if not self.device.is_desktop and GameUi._is_netease_webview_overlay(getattr(self.device, 'image', None)):
            logger.warning("Detected NetEase built-in WebView overlay; tapping bottom-right exit (1253, 680)")
            self.device.click(1253, 680, control_name="UI_NETEASE_WEBVIEW_EXIT")
            self._record_unknown_close_event("netease_webview_exit")
            time.sleep(0.8)
            return True

        # 实测 2026-12-02：好友悬赏协作邀请弹窗可能因缩放分数略低于 0.8 未被 _burst 捕获，
        # 未知页阶段优先用模板+OCR 兜底处理，避免整任务被邀请框挡住卡死。
        if not self.device.is_desktop and GameUi._dismiss_wanted_invite_popup(self):
            return True

        # 实测 2026-11-30：刷本缺体力弹出「体力补给推荐」时点右上角 X 关闭，绝不碰勾玉购买按钮。
        # 先用极速红叉像素预筛，避免普通页面每次未知页排查白跑重型 OCR 耗电发热。
        if not self.device.is_desktop and GameUi._has_ap_supply_close_red_badge(getattr(self.device, 'image', None)):
            try:
                ap_title = str(self.O_AP_SUPPLY_TITLE.ocr(self.device.image) or "")
            except Exception:  # noqa: BLE001
                ap_title = ""
            if "体力补给" in ap_title or "补给推荐" in ap_title:
                logger.info("Detected AP supply recommendation modal; tapping top-right close X (1188, 82)")
                self.device.click(1188, 82, control_name="UI_AP_SUPPLY_CLOSE")
                self._record_unknown_close_event("ap_supply_close")
                time.sleep(0.8)
                return True

        if not self.device.is_desktop and self._close_android_graphics_notice():
            logger.info("Dismissed Android graphics settings notice")
            self._record_unknown_close_event("android_graphics_continue")
            time.sleep(0.8)
            return True

        logger.warning("Try switch to a supported page")
        for action in [*self.navigator.local_unknown_closers, *self.DEFAULT_UNKNOWN_CLOSERS]:
            action_name = self._action_name(action)
            # 若最后3次执行的都是该动作，则跳过该动作尝试其他动作
            if len(self.navigator.unknown_close_history) >= 3 and \
                    self.navigator.unknown_close_history[-3:] == [action_name] * 3:
                continue
            if self._execute_action(action, interval=1.5, skip_first_screenshot=False):
                self._record_unknown_close_event(f"{action_name}")
                # 关掉未知界面后等待页面变化, 防止多次识别到未知界面
                time.sleep(random.randrange(8, 16, 1) / 10)
                return True
        learned_template = getattr(self, 'ai_try_learned_template', None)
        ai_template_repeated = (
            len(self.navigator.unknown_close_history) >= 2
            and self.navigator.unknown_close_history[-2:] == ['ai_learned_template', 'ai_learned_template']
        )
        if allow_ai and not ai_template_repeated and not getattr(self, '_ai_busy', False) and callable(learned_template):
            if learned_template():
                self._record_unknown_close_event('ai_learned_template')
                return True
        # 兜底：庭院功能面板等弹窗所有模板关闭动作都匹配不到，只有 Android 返回键能关。
        # 若上一步刚取消过「退出游戏」弹窗，严禁立刻再次按返回键（否则会无限循环反复弹退出框）。
        if self.navigator.unknown_close_history and self.navigator.unknown_close_history[-1] == "android_exit_cancel":
            logger.warning("Skipping back key right after cancelling Android exit dialog")
            self._record_unknown_close_event("skip_back_after_exit_cancel")
            time.sleep(0.8)
            return False
        # 手机端必须定向发到后台虚拟屏（press_back），避免把用户主屏正在用的 App 退掉。
        try:
            if not self.device.is_desktop and callable(getattr(self.device, 'press_back', None)):
                self.device.press_back()
            else:
                self.device.adb_shell(['input', 'keyevent', '4'])
            self._record_unknown_close_event('back_key')
            time.sleep(1.0)
            return True
        except Exception as error:  # noqa: BLE001
            logger.debug(f'Back key fallback failed: {error}')
        self._record_unknown_close_event(f"None")

        @run_once
        def app_check():
            if not self.device.app_is_running():
                raise GameNotRunningError("Game not running")

        @run_once
        def minicap_check():
            if self.config.script.device.control_method == "uiautomator2":
                self.device.uninstall_minicap()

        @run_once
        def rotation_check():
            self.device.get_orientation()

        app_check()
        minicap_check()
        rotation_check()
        return False

    def _finalize_arrival(self, destination: Page, confirm_wait: float, start_time: float) -> bool:
        """统一处理到达目标页后的收尾动作。

        到达判定已由调用方完成（跳转边到达等待的两帧确认，或当前页刷新返回的两帧确认结果），
        本方法不再重复确认，只负责收尾：刷新当前页缓存、幂等触发进入成功钩子、按需等待、输出到达日志。

        Args:
            destination: 已确认到达的目标页面。
            confirm_wait: 到达后额外等待的确认时间。
            start_time: 本次导航开始时间戳，用于输出耗时。

        Returns:
            固定返回 True，表示已到达目标页面。
        """

        self.navigator.current_page = destination
        self._run_enter_success_hooks_if_needed(destination)
        if confirm_wait > 0:
            Timer(confirm_wait, count=int(confirm_wait // 0.5)).start().wait()
        logger.attr(f'{time.time() - start_time:.1f}s', f"Page arrived {destination}")
        return True

    def finish_task_navigation(self) -> bool:
        """任务收尾导航：兼容 xylolit-mu 分支的任务代码，默认回到庭院。"""
        if getattr(self.config, 'defer_task_courtyard_return', False):
            logger.info('Keep current page for scheduler handoff')
            return True
        from tasks.GameUi.default_pages import page_main
        return self.goto_page(page_main)

    def goto_page(self, destination: Page, confirm_wait: float = 0, skip_first_screenshot: bool = True,
                  timeout: int = 30, *, accepted_pages: tuple[Page, ...] = ()) -> bool | None:
        """导航到目标页面。

        Args:
            destination: 目标页面。
            confirm_wait: 到达目标页面后额外等待的确认时间。
            skip_first_screenshot: 是否复用当前截图。
            timeout: 无有效进展超时时间，单位秒。
            accepted_pages: 可直接继续任务的其他页面，识别到后无需转往目标页。

        Returns:
            是否成功到达目标页面。

        Raises:
            GamePageUnknownError: 无法恢复到可导航状态或无法推进到目标页面时抛出。
        """

        destination = self.navigator.resolve_page(destination) or self.navigator.add_page(destination)
        logger.hr(f"UI goto {destination}")
        start_time = time.time()
        progress_timer = Timer(timeout).start()
        # 关闭按钮/返回键执行成功不代表页面已恢复；未知页等待不能因此无限续期。
        unknown_timer = Timer(timeout).start()
        ai_recovery_attempted = False
        last_progress_signature: tuple[str, str] | None = None
        last_detected_page_key: str | None = None
        repeated_failure_transition_key: str | None = None
        repeated_failure_count = 0
        last_repeated_failure_close_result: str | None = None

        def try_ai_recovery() -> bool:
            nonlocal ai_recovery_attempted
            recover = getattr(self, 'ai_recover_unknown_page', None)
            if ai_recovery_attempted or getattr(self, '_ai_busy', False) or not callable(recover):
                return False
            ai_recovery_attempted = True
            try:
                if recover():
                    progress_timer.reset()
                    unknown_timer.reset()
                    return True
            except Exception as error:  # noqa: BLE001
                logger.warning(f'[AI] Navigation recovery failed: {type(error).__name__}')
            return False

        def reset_repeated_transition_failures() -> None:
            nonlocal repeated_failure_transition_key, repeated_failure_count
            repeated_failure_transition_key = None
            repeated_failure_count = 0

        while True:
            current = self._refresh_current_page(destination, skip_first_screenshot)
            skip_first_screenshot = False

            if current is None:
                close_success = self.close_unknown_pages(skip_first_screenshot=False)
                if unknown_timer.reached() or (not close_success and progress_timer.reached()):
                    if try_ai_recovery():
                        continue
                    self._log_navigation_timeout(
                        destination,
                        last_path_signature=last_progress_signature,
                        repeated_failure_transition_key=repeated_failure_transition_key,
                        repeated_failure_count=repeated_failure_count,
                        last_repeated_failure_close_result=last_repeated_failure_close_result,
                    )
                    raise GamePageUnknownError(f"Cannot goto page[{destination}]")
                if close_success:
                    progress_timer.reset()
                    last_progress_signature = ("close_unknown", destination.key)
                    last_detected_page_key = None
                    reset_repeated_transition_failures()
                continue

            unknown_timer.reset()
            if current.key != last_detected_page_key:
                self._run_enter_success_hooks_if_needed(current)
                progress_timer.reset()
                last_detected_page_key = current.key
                reset_repeated_transition_failures()

            if current == destination or any(current.key == page.key for page in accepted_pages):
                # current 来自 _refresh_current_page，其返回已是两帧稳定确认的结果，无需再次 confirm。
                return self._finalize_arrival(current, confirm_wait, start_time)

            path = self._build_path(current, destination)
            if not path:
                if self.close_unknown_pages(skip_first_screenshot=False):
                    progress_timer.reset()
                    last_progress_signature = ("close_unknown", current.key)
                    reset_repeated_transition_failures()
                    continue
                if progress_timer.reached():
                    if try_ai_recovery():
                        continue
                    self._log_navigation_timeout(
                        destination,
                        last_path_signature=last_progress_signature,
                        repeated_failure_transition_key=repeated_failure_transition_key,
                        repeated_failure_count=repeated_failure_count,
                        last_repeated_failure_close_result=last_repeated_failure_close_result,
                    )
                    raise GamePageUnknownError(f"Cannot goto page[{destination}]")
                continue

            path_signature = (current.key, " -> ".join(transition.key for transition in path))
            if path_signature != last_progress_signature:
                progress_timer.reset()
                last_progress_signature = path_signature
            logger.info(f"Current page: {current}. Following path:")
            logger.info(" -> ".join([current.name, *[transition.destination.name for transition in path]]))

            advanced = True
            for transition in path:
                if not self._execute_transition(transition):
                    advanced = False
                    if repeated_failure_transition_key == transition.key:
                        repeated_failure_count += 1
                    else:
                        repeated_failure_transition_key = transition.key
                        repeated_failure_count = 1
                    if repeated_failure_count % self.REPEATED_TRANSITION_FAILURE_THRESHOLD == 0:
                        close_success = self.close_unknown_pages(skip_first_screenshot=False)
                        logger.warning(f"Transition {transition.key} repeated failure close result: {close_success}")
                        if close_success:
                            progress_timer.reset()
                            last_progress_signature = ("close_unknown_after_repeated_failure", transition.key)
                            reset_repeated_transition_failures()
                    break
                progress_timer.reset()
                last_detected_page_key = transition.destination.key
                last_repeated_failure_close_result = None
                reset_repeated_transition_failures()

            if advanced and self.navigator.current_page == destination:
                # _execute_transition 的到达等待已对目标页完成两帧确认，直接收尾返回，避免回环重复确认。
                return self._finalize_arrival(destination, confirm_wait, start_time)
            if progress_timer.reached():
                if try_ai_recovery():
                    continue
                self._log_navigation_timeout(
                    destination,
                    last_path_signature=last_progress_signature,
                    repeated_failure_transition_key=repeated_failure_transition_key,
                    repeated_failure_count=repeated_failure_count,
                    last_repeated_failure_close_result=last_repeated_failure_close_result,
                )
                raise GamePageUnknownError(f"Cannot goto page[{destination}]")

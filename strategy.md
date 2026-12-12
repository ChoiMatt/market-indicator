Here is a plain-language breakdown of both backtest studies ([sector_swing_backtest_study.md](file:///C:/Users/User/.gemini/antigravity/brain/2b93b85d-9e28-4134-95db-8cbfab7f768f/sector_swing_backtest_study.md) and [multiyear_etf_and_stock_layer_study.md](file:///C:/Users/User/.gemini/antigravity/brain/2b93b85d-9e28-4134-95db-8cbfab7f768f/multiyear_etf_and_stock_layer_study.md))—first in **English**, then in **中文**, followed by concrete **trading strategies** you can actually use.

---

## English — Layman Explanation

### What did we actually test?
Think of a **backtest** like a flight simulator for trading rules. Instead of guessing whether your dashboard's signals make money, we ran them on **real historical stock and ETF prices** using strict, honest rules:
- You only see the dashboard **after the market closes**, so you can only buy at **tomorrow's opening price** (no "cheating" with hindsight).
- Every trade pays realistic trading fees/slippage (`0.10%` for ETFs, `0.20%` for single stocks).
- First we tested **2026** (all `5,543` US stocks), and then—to make sure we weren't fooled by one unusual year—we stress-tested the rules across **10 full years (`2017–2026`)** on the actual 11 SPDR Sector ETFs (`XLK`, `XLE`, `XLV`, `XLF`, etc.) through crashes (2018, COVID 2020, 2022 bear market) and bull markets (2019, 2021, 2023–2024).

### The 5 Big Plain-English Takeaways

1. **Buying "Just Waking Up" Sectors (`Early Turnaround`) Was the #1 Winner Across All 10 Years**
   - Imagine a sector that has been beaten down for 3 months (nobody wants it anymore), and suddenly it starts bouncing faster than its 3-month trend.
   - Across **10 years (`115` trades)**, buying these **`Early Turnaround`** Sector ETFs and holding for **21 trading days (~1 month)** won **64% of the time**, beat `SPY` by **`+0.67%` per trade**, worked in **both bull and bear years**, and had a worst drop (max drawdown) of only **`-15.8%`**—less than **half** of `SPY`'s **`-33.8%`** crash!

2. **When the Whole Market Panics (`Deep Oversold Flush`), Buy the Strongest Leaders on Sale**
   - When the whole market gets badly stretched downward (`SPY ATR <= -2.0` or `% > 20D <= 25%`), fear is peaking.
   - Over 10 years (`111` trades), buying the **Top 3 strongest leadership (`Lift`) Sector ETFs** during those panic flushes and holding for **21 trading days** won **64% of the time** and averaged **`+1.87%` per trade** (`+0.35%` better than `SPY`).

3. **Chasing Already-Popular Sectors (`True Broad Leader`) Was a Trap!**
   - This was the biggest surprise. On your dashboard, **`True Broad Leader`** sounds like the best thing to buy.
   - In reality, by the time an entire sector hits `True Broad Leader`, it has **already been running hot for 3 months** and everyone is crowded into it. Over a **2–3 week swing**, chasing it actually **lost money over 10 years (`-1.24%/yr`)** while `SPY` made `+13.8%/yr`!
   - **Rule of thumb**: `True Broad Leader` means *"tighten your stop-loss and protect profits,"* **NOT** *"chase a brand-new buy."*

4. **Avoid "Fake Strength" (`Defensive Illusion`) — and Don't Blindly Short `Breadth Spread`**
   - **`Defensive Illusion`** means a sector only *looks* like a leader because other sectors are falling faster, even though its own stocks are flat or falling. Over 10 years it went nowhere (`-0.11%/yr`). Simply stay away from it.
   - **`Breadth Spread` (`% > 20D − % > 50D`)**: In 2026 alone, shorting when `Spread >= +8` looked amazing. **Good thing we checked 10 years!** Over 2017–2025, shorting `Spread >= +8` actually **lost money (`35%` win rate)** because a big positive spread often happens right at the start of a V-shaped bull rally (like April 2020). However, a **negative spread (`<= -8`) during a healthy market (`% > 50D >= 45%`)** *did* remain a solid dip-buying zone across 10 years.

5. **Sector ETFs Beat Individual Stock-Picking Almost Every Time**
   - We tested 6 ways of picking individual stocks inside winning sectors. **Sector ETFs beat 11 out of 12 individual-stock strategies** on smoothness and drawdown because ETFs don't blow up on surprise earnings misses.
   - The **only** single-stock filter that beat the Sector ETF (`+15.4%` vs `+11.5%` in 2026) used the exact same idea: buy liquid stocks (`>= \$15`, `>= \$20M` daily volume) that are **not already overextended** (`3-month return < +15%`) and are **just starting to turn up** (`L2D` filter—now built right into your dashboard).

---

## 中文 — 白話解說

### 我們到底做了什麼回測（Backtest）？
你可以把「回測」想像成**交易策略的飛行模擬器**。我們不是靠猜測來判斷儀表板準不準，而是把儀表板裡的訊號套用到**真實歷史股價**上，並且遵守非常嚴格、不作弊的規則：
- 每天**收盤後**看到儀表板訊號，**隔天開盤價**才買進（完全沒有偷看未來價格）。
- 每一筆交易都扣掉真實交易成本與滑價（ETF 扣 `0.10%`，個股扣 `0.20%`）。
- 我們先測了 **2026 年**（全美 `5,543` 檔股票），但為了避免「剛好只在 2026 年有效」的假象，我們接著拉了 **完整 10 年（`2017–2026`）的真實 11 大板塊 ETF（`XLK`, `XLE`, `XLV`, `XLF` 等）**，經歷過 2018 跌勢、2020 疫情崩盤、2022 升息熊市，以及 2019、2021、2023–2024 的大牛市，檢驗哪些訊號真正禁得起時間考驗。

### 5 個最重要的白話結論

1. **買「剛從谷底翻身」的板塊（`Early Turnaround`），是 10 年來最強的訊號**
   - 想像一個板塊已經冷門下跌了三個月（沒人要、籌碼很乾淨），突然間這一個月開始加速反彈。
   - 在 **10 年（`115` 筆交易）** 裡，只要買進 **`Early Turnaround`** 板塊 ETF 並持有 **21 個交易日（約 1 個月）**：勝率高達 **64%**、平均每筆贏過大盤 `SPY` **`+0.67%`**、**牛市和熊市都能跑贏大盤**，而且 10 年最大跌幅（Max Drawdown）只有 **`-15.8%`**，不到大盤 `SPY` 崩盤幅度（`-33.8%`）的**一半**！

2. **全市場恐慌超賣時（`Deep Oversold Flush`），趁打折買最強領頭羊**
   - 當大盤跌太深（`SPY ATR <= -2.0` 或 `% > 20D <= 25%`），代表市場陷入恐慌拋售。
   - 過去 10 年（`111` 筆交易）裡，這時候去買 **`Lift` 排名前三強的板塊 ETF**、持有 **21 個交易日**，勝率 **64%**，平均每筆賺 **`+1.87%`**（贏過 `SPY` `+0.35%`）。

3. **不要去追已經漲翻天的明星板塊（`True Broad Leader` 反而是波段陷阱！）**
   - 這是整個研究最反直覺的發現。字面上看 **`True Broad Leader`** 好像最強，但因為它是看過去三個月的漲幅，等整個板塊都變成 `True Broad Leader` 時，往往已經**太擁擠、短線過熱**。
   - 過去 10 年如果專門去追 `True Broad Leader` 做 2–3 週短波段，結果居然是**倒賠（年化 `-1.24%`）**，而同期 `SPY` 年化是 `+13.8%`！
   - **白話口訣**：看到 `True Broad Leader` 代表「**持有者把停損往上移、準備分批獲利**」，**千萬別這時候才衝進去追高**。

4. **避開「假強勢」（`Defensive Illusion`），也不要無腦做空 `Breadth Spread`**
   - **`Defensive Illusion`（防禦假象）**是指某個板塊其實根本沒漲，只是因為別的板塊跌更慘，才讓它看起來排在前面。過去 10 年買它幾乎不賺錢（年化 `-0.11%`），看到直接跳過就對了。
   - **`Breadth Spread`（`% > 20D − % > 50D`）**：只看 2026 年的話，當 `Spread >= +8` 時放空超賺；但**還好我們測了 10 年！** 放到 `2017–2025` 一看，放空它其實會**虧錢（勝率只有 35%）**，因為大跌後的 V 型大反轉剛啟動時（像 2020 年 4 月）也會出現很大的正數！真正 10 年都有效的是：**當大盤中期偏多（`% > 50D >= 45%`）且短線拉回（`Spread <= -8`）時，屬於健康回檔買點**。

5. **買板塊 ETF 比自己挑個股更穩、更賺**
   - 我們在轉強板塊裡測試了 6 種挑個股的方法，結果 **12 種個股組合裡有 11 種都輸給直接買板塊 ETF**（波動大兩倍、又容易踩到財報暴雷）。
   - **唯一**在 2026 年贏過板塊 ETF 的選股法，其實是用同樣邏輯找「**還沒漲過頭、剛起漲的大型流動股**」（股價 `>= \$15`、日均成交額 `>= \$20M`、三個月漲幅 `< +15%`、近 5 日與 21 日轉正且站上 20 日線）——也就是你儀表板現在已經內建的 **`L2D` 候選股**。

---

## Conclusion: 3 Concrete Strategies You Can Use / 總結：3 套可直接執行的實戰策略

All of these signals are now calculated automatically every day in your dashboard's new **Sector Swing Radar** section. Pick the one that matches your risk tolerance:

### Strategy 1 — "Core + Swing Overlay" (Best Overall Return / 推薦首選：大盤核心＋板塊波段加碼)
- **Best for**: Long-term growth while beating `SPY` (10-year real ETF backtest: **`+16.89%/yr`** vs `SPY` **`+13.83%/yr`**, `t = +3.63`, beat `SPY` by `+12.4%` in the 2022 bear market and `+13.4%` in 2026).
- **How to run it**:
  1. Keep your default money parked in **`SPY`** (or `VOO`).
  2. Split your account into **3 slots** (`~33%` each).
  3. After market close, check the **Sector Swing Radar**:
     - If any Sector ETF shows **`BUY: Oversold Flush`** or **`BUY: Early Turnaround`**, swap 1 slot (`33%`) from `SPY` into that Sector ETF at the **next morning's open**.
     - Hold for **21 trading days (~1 month)**, then rotate that slot back into `SPY` (or into a new `BUY` signal).
- **中文重點**：平常資金放在 `SPY`，分成 3 等份（各約 33%）。收盤後只要 **Sector Swing Radar** 出現 **`BUY: Oversold Flush`** 或 **`BUY: Early Turnaround`**，隔天開盤就把其中一份從 `SPY` 換到該板塊 ETF，抱滿 **21 個交易日（約一個月）** 再換回 `SPY`。10 年真實回測年化 **`+16.89%`**（贏過 `SPY` 的 `+13.83%`）。

### Strategy 2 — "Low-Drawdown Tactical Swing" (Conservative / 穩健低回撤：現金＋只做谷底翻身)
- **Best for**: Protecting downside and sleeping well during bear markets (10-year backtest: **`-15.8%` max drawdown** vs `SPY`'s **`-33.8%`**, positive in **8 out of 10 years**; with `3%` T-bills on idle cash + both triggers, **`+12.8%/yr`** and **9/10 positive years**).
- **How to run it**:
  1. Keep idle money in **cash / short-term T-bills (e.g., `SGOV` / `BIL`)**.
  2. Only deploy `1/3` per slot when **`BUY: Early Turnaround`** (or **`BUY: Oversold Flush`**) fires on the Radar; exit back to cash after **21 trading days**.
  3. Optional guardrail: set a **`-5%` stop-loss** per Sector ETF position if you prefer tighter risk control.
- **中文重點**：沒訊號時把錢放現金或短債（如 `SGOV`），**只在** Radar 亮出 **`BUY: Early Turnaround`**（或 **`BUY: Oversold Flush`**）時，隔天開盤投入 `1/3` 資金買進該板塊 ETF，抱滿 **21 個交易日**就收回現金。10 年最大回撤僅 `-15.8%`，適合最怕大跌的保守波段操作。

### Strategy 3 — "Sector ETF + Optional L2D Individual Stock Booster" (Active / 進階：板塊為主＋少量個股加速)
- **Best for**: Traders who want extra upside on market pullbacks without blind stock-picking.
- **How to run it**:
  1. Use Strategy 1 or 2 with **Sector ETFs** for `70%–80%` of your swing capital.
  2. When a **`BUY: Uptrend Pullback`** or **`BUY: Oversold Flush`** triggers, allocate a smaller slice (`20%–30%`) to the **Top 2–3 `L2D` Stock Picks** listed on that sector's row—**never** buy stocks that are already up `+30%+` over 3 months, avoid buying right before an earnings report, and use a **`-7%` stop-loss** on each stock.
- **中文重點**：`70%–80%` 資金仍以板塊 ETF 為主力；只有在市場拉回訊號出現時，才撥 `20%–30%` 資金從該板塊的 **`Top L2D Stock Picks`** 裡挑 2–3 檔（避開即將公布財報的個股，並設 **`-7%` 停損**），切忌去追三個月已經大漲的熱門股。

### 3 Rules to Never Break / 3 條千萬別犯的避坑鐵則
1. **Do NOT chase `CAUTION: Crowded Leader` (`True Broad Leader`)** for fresh 2–3 week entries—use it to trail stops on winners you already own. *(別去追已過熱的 `True Broad Leader`，那是拿來移動停利、不是追高進場的。)*
2. **Never buy `AVOID: Defensive Illusion`**—it looks strong only because everything else dropped harder. *(絕不買 `Defensive Illusion` 假強勢板塊。)*
3. **Stay disciplined with position sizing (max 3 slots) and don't force trades on quiet days**—sitting in `SPY` or cash when the Radar says *"None today"* is where half your edge comes from. *(嚴格遵守最多 3 檔配置，沒訊號就安心待在 `SPY` 或現金，不手癢亂進場才是長期勝出的關鍵。)*
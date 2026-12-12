# 美股市場廣度與產業動能監控儀表板 — 完整指南

這份文件完整說明本專案的功能、儀表板各區塊與 KPI 指標卡的意義、最新加入的 **廣度價差（Breadth Spread）** 與 **10 年回測驗證板塊波段雷達（Sector Swing Radar）** 如何運作、基於 10 年真實 ETF 回測的實戰交易策略、部署方式，以及底層程式碼架構。

---

## 1. 儀表板包含哪些資訊（頂部控制列、6 張 KPI 卡片與 6 大分析區塊）

本系統參考 **Kelileo CUP Market Monitor** 架構設計，並擴充了 **10 年驗證的板塊 ETF 波段雷達**。每個交易日依序回答四個核心問題：
1. *「大盤整體健康嗎？是否過度延伸？」*
2. *「我們目前處於中期多空循環的哪個位置？」*
3. *「今天有哪些 SPDR 板塊 ETF（`XLK`–`XLU`）出現經統計驗證的波段買賣訊號？」*
4. *「底層究竟是哪些細分產業正在領漲或輪動？」*

當你開啟 [site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html)（或你的線上 GitHub Pages 網址）時，會看到 **日期切換控制列**、**6 張頂部 KPI 卡片** 與 **6 大分析區塊**：

### 頂部控制列與歷史日期切換器
- **狀態徽章（`FINAL EOD` / `PRELIM` / `DEMO`）：** 顯示報告使用的是正式收盤結算資料（`FINAL EOD`），或美東 16:20 盤後初版資料（`PRELIM`，此時 S&P 500 可能會暫時標示 `(Proxy)`）。
- **歷史日期下拉選單（`YYYY-MM-DD (Latest)`）：** 透過 `site/history.json`，讓你隨時一鍵切換瀏覽任何已存檔交易日的完整互動報告（`site/YYYY-MM-DD/`）。
- **主題與匯出按鈕：** 一鍵切換淺色／深色模式（會同步重新配色所有 Plotly 圖表），以及列印／另存 PDF。

### 頂部 6 張 KPI 卡片（10 秒掌握大盤狀態）
1. **S&P 500 Close & Daily Chg %（標普 500 收盤與單日漲跌幅）：** 官方標普 500 收盤點位與單日漲跌幅（正式資料結算前若暫以 `SPY` 推估會標示 `(Proxy)`）。用來對照「表面指數」與「底層個股真實表現」。
2. **4% Pulse (`UP / DN`) 與 `10d Ratio`（4% 動能脈衝與 10 日比值）：**
   - **`UP 4%`（綠色）：** 當日收盤上漲 `>= +4%` 的流動性美股家數（`>= 300` 代表強烈機構買盤／廣度推進）。
   - **`DN 4%`（紅色）：** 當日收盤下跌 `<= -4%` 的流動性美股家數（`>= 300` 代表重度機構拋售／恐慌清算）。
   - **`10d Ratio`：** 過去 10 個交易日 `UP 4%` 總和除以 `DN 4%` 總和。`> 1.00` 代表近兩週買方主導短線動能（`>= 2.0` 為強勢）；`< 1.00` 代表賣方控盤（顯示紅底警示）。
3. **Breadth (`>20D / >50D`) 與 `Spread` *(新增)*：**
   - **`% > 20D`：** 股價站上 20 日均線（約 1 個月短線趨勢）的合格股票比例（`<= 10%` 極度恐慌洗盤、`<= 25%–30%` 超賣、`>= 70%–90%` 強勢／超買）。
   - **`% > 50D`：** 股價站上 50 日均線（約 2.5 個月中期趨勢）的合格股票比例（`<= 20%` 洗盤、`>= 70%–80%` 廣泛多頭）。
   - **`Spread`（`% > 20D − % > 50D` 廣度價差）：** 衡量短線廣度相對於中期趨勢的張力。`<= -8.0` 標示青藍色（短線拉回超跌），`>= +8.0` 標示琥珀色（短線急彈／背離觀察）。
   - **`U_breadth`（`股票總數`）：** 通過 `Close >= $5.00` 且 `Volume >= 300,000` 篩選的美國普通股與 ADR 總數（正常約 `1,800–2,800` 檔）。
4. **SPY / QQQ ATR Extension（`(Close − EMA50) / ATR14` 均線乖離倍數）：** 「橡皮筋」指標，以 14 日 Wilder ATR 為單位，衡量 `SPY` 與 `QQQ` 偏離 50 日 EMA 的程度（`0.0` = 緊貼 50 日 EMA；`<= -2.0` = 觸發深度超賣洗盤訊號；`<= -5.0` / `>= +5.0` = 極端延伸）。
5. **`動力股佔比`（MLI %）：** 動能池（`U_mom`）中過去 63 個交易日漲幅 `>= +20%` 的強勢股佔比（`MLT N / U_mom`），並對照 10 年歷史循環區間（`<= 4.1%` 極端洗盤、`4.1%–6.3%` 超賣區、`6.3%–15.4%` 低於中位數、`15.4%–31.1%` 健康多頭、`>= 39.4%` 過熱狂熱）。
6. **Rotation Corr `r(Δlift, pace)`（輪動相關係數）：** 橫跨所有合格產業（`base >= 20`），計算相對份額變化（`Δlift`）與絕對漲速加速度（`pace`）的皮爾森相關係數（`-1.00` 到 `+1.00`）。高度正相關（`+0.50`～`+1.00`）代表乾淨的真輪動；接近零（`-0.35`～`+0.35`）代表盤面震盪背離，必須同時檢查 `pace`，避免踩到防禦假象陷阱。

---

### Section 1 · 每日市場廣度與動能總表（近 42 個交易日）
追蹤 **廣度池（$U_{\text{breadth}}$）**——收盤價 $\ge \$5.00$ 且成交量 $\ge 300{,}000$ 股的美國普通股與 ADR（排除 ETF、權證、特別股、認股權、單位股、嬰兒債與封閉式基金）：
- **S&P 500 Close & Chg %：** 美東 16:20 初版若暫以 `SPY` 漲跌幅推估，會標註 `*`。
- **`UP 4%` / `DN 4%`：** 當日勝出方以淺色標示；**達 `>= 300` 時以深色標示**（機構買盤推進或重度拋售）。
- **`10d Ratio`：** 四捨五入後 `< 1.00` 顯示紅色警示（短線由賣方主導）。
- **`% > 20D` 與 `% > 50D`：** 分子分母皆排除上市未滿 20／50 日的新股；於超賣與超買極端值自動變色提示。
- **`Spread`（`% > 20D − % > 50D`）*(新增)*：** **`<= -8.0` 標示青藍色**（若同時 `% > 50D >= 45%` 屬多頭健康回檔區），**`>= +8.0` 標示琥珀色**（空頭反轉初期的 V 型急彈，或在 `% > 50D < 50%` 且 `MLI %` 偏弱時作為背離警戒）。
- **`SPY ATR` 與 `QQQ ATR`：** $(\text{Close} - \text{EMA}_{50}) / \text{Wilder\_ATR}_{14}$。
- **`MLT N`、`動力股佔比`（MLI %）、`股票總數`：** 動能領頭股家數、佔比與廣度池總股票數。

### Section 2 · 4% 動能脈衝圖（互動雙向柱狀圖）
以互動式 Plotly 雙向柱狀圖呈現近約 65 個交易日的 `UP 4%`（零軸上方綠色）與 `DN 4%`（零軸下方紅色），並搭配 $\pm 300$ 虛線基準，一眼辨識機構廣度推進與連續派發群聚。

### Section 3 · 動力股佔比（`MLI %`）與市場循環區間圖
切換至 **動能池（$U_{\text{mom}}$）**——收盤價 $\ge \$5.00$、**日成交額 $\ge \$5\text{M}$** 且至少有 63 個交易日歷史的普通股與 ADR：
- **動能領頭股（`MLT N`）：** 過去 63 個交易日報酬 $R_{63} \ge +20\%$ 的股票。
- **MLI %（$p_0$）：** $K_t / N_t$，繪製過去 6 個月（約 126 個交易日）走勢並套疊 10 年歷史百分位區間：**P5 (`4.1%`) / P10 (`6.3%`)** 洗盤超賣區、**中位數 (`15.4%`) – P90 (`31.1%`)** 健康多頭區、**P95 (`39.4%`)** 狂熱過熱區。
- 在本地累積滿 **500 個以上無前視偏差的歷史交易日**（`min_empirical_mli_days = 500`）前，圖表採用公開 10 年參考基準帶，達標後自動切換為本地實證百分位。

### Sector Swing Radar · 10 年回測驗證板塊波段雷達（2017–2026）*(新增)*
位於 Section 2 與 Section 3 圖表正下方，將大盤廣度與動能數據轉化為**可直接執行的 SPDR 板塊 ETF（`XLK`–`XLU`）波段訊號**，且僅納入通過 **10 年（`2017–2026`，`2,393` 個交易日）** 真實 ETF 壓力測試的規則：

1. **大盤波段狀態橫幅（Market Swing Regime Banner）：** 自動將當日大盤歸類為四種狀態之一：
   - **`Deep Oversold Flush`（深度超賣洗盤）**（`SPY ATR <= -2.0` 或 `% > 20D <= 25%`）：積極進攻區——買進 **`Lift` 排名前三強的板塊 ETF**（持有 21 個交易日；10 年回測 `t = +2.59`、勝率 `64.0%`、跑贏 `SPY` `+0.35%`）。
   - **`Uptrend Breadth Pullback`（多頭廣度拉回）**（`Breadth Spread <= -8.0` 且 `% > 50D >= 45%`）：健康回檔買點——買進 **板塊內部 `Sec Spread` 排名前三強的板塊 ETF**（持有 15 個交易日；10 年回測 `t = +2.30`）。
   - **`Breadth Surge / Divergence Watch`（廣度急彈／背離觀察）**（`Breadth Spread >= +8.0` 且 `% > 50D < 50%`）：警戒觀察區——10 年統計呈 U 型（若 `MLI` 同步上升常是 V 型大底推進；若 `MLI` 停滯偏弱則可能是派發陷阱），切忌追高擁擠領漲板塊。
   - **`Normal Rotational Regime`（常態輪動環境）**：一般狀態——精選 **`Early Turnaround`** 板塊 ETF（持有 21 個交易日；10 年回測 `t = +3.28`、勝率 `64.3%`、跑贏 `SPY` `+0.67%`、最大回撤僅 `-15.8%`）。
2. **即時訊號摘要列：** 三張速覽卡片，一眼列出當日的 **Active Buy Triggers（有效買進訊號）**、**Early Rotation Watchlist（早期輪動觀察）** 與 **Caution / Hard Avoid（警戒／避開名單）**。
3. **11 大板塊 ETF 波段總表（`XLK`, `XLF`, `XLV`, `XLI`, `XLY`, `XLB`, `XLRE`, `XLE`, `XLP`, `XLC`, `XLU`）：**
   - 欄位包含：`Lift`、`63d Med`、`Pace`、`Sec >20D`、`Sec Spread`（板塊內部 `%>20D − %>50D`）、`Archetype`、**`Swing Signal`** 與 **`Top L2D Stock Picks`**。
   - **操作訊號徽章定義：**
     - **`BUY: Oversold Flush`** — 大盤恐慌洗盤時 `Lift` 前三強板塊（排除 `Defensive Illusion`）。
     - **`BUY: Early Turnaround`** — 符合 Section 5.3 定義的 `Early Turnaround` 板塊（`lift <= 0.65`、`63d med <= -5%`、`pace >= +1.5%`），且當日非恐慌拋售（`DN 4% < 300`）。
     - **`BUY: Uptrend Pullback`** — 大盤多頭拉回時，內部廣度修復（`Sec Spread`）前三強板塊。
     - **`WATCH: Early Rotation`** — 尚未擁擠且短線開始加速的新興轉強板塊（`lift <= 0.85`、`63d med < 0%`、`pace >= +1.5%`、`5d med > 0%`），**或者**已出現 `Early Turnaround` 但因當日重度賣壓（`DN 4% >= 300`）而暫緩進場的板塊。
     - **`CAUTION: Crowded Leader`** — 屬於 `True Broad Leader` 的過熱擁擠板塊；**切勿**在此追高做 2–3 週新波段（10 年回測 15 日追高年化為 `-1.24%`），僅適合現有持倉移動停利。
     - **`AVOID: Defensive Illusion`** — 嚴格避開（10 年做多年化 `-0.11%`）。
   - **第二層 `Top L2D Stock Picks`（精選個股候選）：** 為每個板塊篩出最多 3 檔通過 `L2D` 機構流動性與未擁擠反轉條件的個股：`Close >= $15`、`20 日日均成交額中位數 >= $20M`、`ret_63d < +15%`、`ret_21d > 0%`、`ret_5d > 0%` 且 `Close > 20 SMA`，並依個股 `stock_pace`（`ret_21d − ret_63d / 3`）由高到低排序。

### Section 4 · 產業動能 — 強弱位階表（59 個自訂美股產業）
對所有成分股數 `base_n >= 20` 的產業進行排名（未分類個股與 `< 20` 檔的小產業不參與排名，統一列於表尾說明）：
- **`滲透率%`（$p_i$）：** 該產業中過去 63 日漲幅 `>= +20%` 的動能股比例。
- **`Lift`（$p_i / p_0$）：** 相對於整體市場的動能集中倍數（附內嵌進度條與 `1.00x` 基準線）。
- **二項檢定 `z`-score 與 FDR 顯著性：**
  $$z_i = \frac{k_i - n_i p_0}{\sqrt{n_i p_0 (1 - p_0)}}$$
  分為 **Tier 1 強勢（$z > +1.96$，依 lift 降序）**、**Tier 2 雜訊帶（$-1.96 \le z \le +1.96$）** 與 **Tier 3 弱勢（$z < -1.96$，依 lift 升序）**。標記 `*` 代表 $|z| > 1.96$，標記 `**` 代表通過 Benjamini–Hochberg FDR $q < 0.05$ 多重檢定校正。
- **`Streak`：** 連續停留於強勢（`+Nd`）或弱勢（`-Nd`）層級的交易天數。
- **`季度 MEDIAN`：** 該產業**所有成分股**的 63 日報酬中位數（用來識破少數飆股撐場的窄幅陷阱）。
- **Playbook Signal 徽章與即時篩選器：** 自動標記產業類型（`True Broad Leader`、`Broad Leader`、`Narrow-Breadth Trap`、`Defensive Illusion`、`Fading Leader`、`Early Turnaround`、`Lagging Industry`、`Neutral`），並支援關鍵字與下拉篩選。

### Section 5 · 產業動能 — 輪動方向（`Δlift` 與 `pace`）
透過互動式四象限散佈圖（`pace` 對 `Δlift`）與前 10 大轉強／轉弱表，追蹤 **過去 21 個交易日的領漲輪動方向**：
- **固定樣本 `Δlift`：** 鎖定今日合格且在 $t - 21$ 與 $t - 84$ 皆有價格的固定成分股（排除新上市 IPO 干擾），計算 $\text{lift}_{i, t} - \text{lift}_{i, t-21}$。
- **`pace`：** $\text{median}(R_{21}) - \frac{\text{median}(R_{63})}{3}$ —— 衡量近 1 個月中位數漲速相較於近 3 個月平均月速是正在加速還是減速。
- **四象限解讀：** 右上 = 真實加速（`Δlift > 0, pace > 0`）；左上 = 防禦／「跌得比較少」假象（`Δlift > 0, pace < 0`）；左下 = 領頭羊退潮（`Δlift < 0, pace < 0`）；右下 = 早期谷底反轉（`低 lift, pace > 0`）。
- **低相關警示橫幅：** 當 $|r(\Delta\text{lift}, \text{pace})| < 0.35$ 時自動跳出提醒。

---

## 2. 10 年回測實證結果與實戰波段策略

在將 **Sector Swing Radar** 寫入正式程式碼前，我們以嚴格無前視偏差的規則（**隔日開盤進場 `Open[t+1]`**、`Close[t+H]` 出場、ETF 扣除 `10 bps` 來回成本、個股扣除 `20 bps` 成本），先測了 **2026 年全美 `5,543` 檔股票**，再進一步在 **完整 10 年（`2017–2026`，`2,393` 個交易日）的真實還原權息 SPDR 板塊 ETF（`XLK`–`XLU` + `SPY`）** 上進行壓力測試。

### 核心實證發現
- **通過 10 年考驗的永恆優勢（已納入雷達）：**
  1. **`Early Turnaround`（持有 21 日）：** `115` 筆交易、**勝率 `64.3%`**、**每筆平均淨報酬 `+1.98%`**、**跑贏 `SPY` `+0.67%`**、獲利因子（PF）**`2.27`**、**`t = +3.28`（`p < 0.001`）**、10 年最大回撤僅 **`-15.78%`**（不到 `SPY` `-33.79%` 的一半），**10 年中有 8 年正報酬**，且無論牛市或熊市／震盪年都跑贏大盤。
  2. **`Deep Oversold Flush` → 買進 `Lift` 前三強板塊 ETF（持有 21 日）：** `111` 筆交易、**勝率 `64.0%`**、**每筆平均淨報酬 `+1.87%`**、**跑贏 `SPY` `+0.35%`**、PF **`1.94`**、**`t = +2.59`**，僅需 `32.5%` 時間在場內。
  3. **必須避開的陷阱：** 追高 **`True Broad Leader`** 持有 15 日，即便在 `SPY` 年化 `+13.83%` 的大牛市裡，10 年下來反而**虧錢（年化 `-1.24%`，每筆輸大盤 `-0.36%`）**；買進 **`Defensive Illusion`** 10 年年化也僅 `-0.11%`（每筆輸大盤 `-0.37%`）。
  4. **板塊 ETF vs. 個股（第二層回測）：** 直接買板塊 ETF 在夏普值上打敗了 **12 種個股策略中的 11 種**，並把最大回撤砍半。唯一跑贏板塊 ETF 的選股法（2026 年 `+15.42%` 對比 ETF `+11.51%`）是 **`L2D`（未擁擠早期反轉股）**——現已內建於雷達表格中。
- **樣本外失效的規則（已刻意從自動放空訊號中移除）：**
  - 在 `Breadth Spread >= +8` 時機械式放空雖然在 2026 年 10 月大賺，但拉長到 **2017–2025 反而虧錢（勝率 `34.9%`、年化 `-1.59%`）**，因為大跌後的 V 型大底反轉（如 2020 年 4 月）也會出現很高的正價差。在大牛市裡裸空 `Defensive Illusion` 亦虧損 `-2.87%/年`，因此它只適合當作 **絕不買進** 的過濾器。

### 3 套可直接執行的實戰策略

| 策略 | 適合對象 | 10 年真實 ETF 回測績效（`2017–2026`） | 簡單執行規則 |
| :--- | :--- | :--- | :--- |
| **1. `SPY` 核心＋雙訊號板塊波段加碼** | 追求長期報酬超越大盤 `SPY` | **年化 `+16.89%`** 對比 `SPY` `+13.83%`（`t = +3.63`、夏普 `0.93`；2022 熊市贏 `SPY` `+12.4%`、2026 贏 `+13.4%`） | 平常資金放 `SPY`（分成 3 等份各約 `33%`）。雷達出現 **`BUY: Oversold Flush`** 或 **`BUY: Early Turnaround`** 時，隔日開盤將一份從 `SPY` 換入該板塊 ETF；抱滿 **21 個交易日**後換回 `SPY`。 |
| **2. 低回撤防守型波段** | 重視下檔保護、怕熊市大跌的穩健型投資人 | **年化 `+12.83%`**（閒置資金放 3% 短債）、**10 年有 9 年正報酬**；單獨做 `Early Turnaround` 最大回撤僅 **`-15.8%`**（`SPY` 為 `-33.8%`） | 沒訊號時資金放現金或短債（`SGOV`/`BIL`）。只在 **`BUY: Early Turnaround`** 或 **`BUY: Oversold Flush`** 觸發時投入 `1/3` 資金，抱滿 **21 個交易日**收回現金（可選設 `-5%` ETF 停損）。 |
| **3. 板塊 ETF 為主＋`L2D` 個股加速器** | 希望在拉回行情中博取更高彈性的積極交易者 | `L2D` 跑贏板塊 ETF（2026 年 `+15.42%` 對比 `+11.51%`；加 `-7%` 停損為 `+9.12%`） | `70%–80%` 資金仍以板塊 ETF 為主。僅在 **`BUY: Uptrend Pullback`** 或 **`BUY: Oversold Flush`** 出現時，撥 `20%–30%` 買入該板塊的 2–3 檔 **`Top L2D Stock Picks`**（避開即將公布財報者，嚴守 **`-7%` 停損**）。 |

### 3 條絕對不能破的避坑鐵則
1. **不要追高 `CAUTION: Crowded Leader`（`True Broad Leader`）** 做 2–3 週新波段——請把它當成「既有獲利部位上移停損」的提醒。
2. **絕對不要買進 `AVOID: Defensive Illusion`**——它只是因為別人跌得更重而顯得相對抗跌。
3. **嚴守最多 3 檔配置，沒訊號絕不手癢亂進場**——當雷達顯示沒有觸發訊號時，安心待在 `SPY` 或現金正是長期勝率的一半來源。

---

## 3. 實盤報告解讀範例（`2026-12-07` 本地快照）

以本地生成的真實報告（[site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html) / [site/summary.json](file:///c:/Users/User/Documents/market_indicator/site/summary.json)）`2026-12-07` 為例：
- **大盤與廣度：** 標普 500 收 `7,222.54`（`-1.02%`），`4% Pulse` 為 `73 UP / 345 DN`（賣壓達 `>= 300` 重度拋售門檻，但 `10d Ratio` 仍維持 `2.06`）；`% > 20D / % > 50D` 為 `49.0% / 48.5%`（`Spread: +0.5` 中性）；`SPY / QQQ ATR Ext` 為 `-1.90 / -2.11`（`SPY` 距 `-2.0` 深度超賣門檻僅差 `0.10` ATR）；`MLI %` 為 `11.9%`（`309 / 2,586`，低於中位數）。
- **板塊波段雷達（Sector Swing Radar）：**
  - 大盤狀態：**`Normal Rotational Regime`**（`Spread +0.5`、`SPY ATR -1.90` 尚未跌破 `-2.0`）。
  - 第一列：**`XLE`（能源）** 的 `lift = 0.14x`、`63d med = -9.8%`、`pace = +3.2%`、`Sec Spread = +16.8`，判定為 **`Early Turnaround`**。但因為當日 `DN 4% = 345 >= 300`，恐慌防護機制自動將它標記為 **`WATCH: Early Rotation`**（*等待大盤重度賣壓降至 300 以下再進場*），並同時列出該板塊前 3 檔 `L2D` 候選股（`KGS`、`KNTK`、`WMB`）。
- **Section 4 & 5（`40` 個合格產業、`0.00%` 未分類）：** `r(Δlift, pace) = +0.01` 觸發背離警示橫幅，提醒你不可單看 `Δlift`（例如 `Building Products & Materials` 雖然 `Δlift +1.25` 但 `pace -2.3%`；相反地 `Computer & Hardware` 則是 `Δlift +1.08` 且 `pace +6.2%` 雙重轉強）。

### 每日 2 分鐘實戰看盤流程
1. **看 KPI 卡片與 Section 1–2：** 檢查 `Breadth Spread`、`SPY ATR`、`10d Ratio`，以及是否出現 `DN 4% >= 300` 恐慌賣壓。
2. **看 Section 3（`MLI %`）：** 確認目前處於 `P5`（`4.1%`）到 `P95`（`39.4%`）的哪個位階，用來決定倉位大小。
3. **看 `Sector Swing Radar`：** 有 **`BUY: Oversold Flush`** 或 **`BUY: Early Turnaround`** 時執行板塊 ETF 進場（持有 21 日）；把 **`WATCH: Early Rotation`** 放入明日追蹤清單；嚴守 **`CAUTION: Crowded Leader`** 與 **`AVOID: Defensive Illusion`** 警戒。
4. **往下鑽研 Section 4 & 5：** 確認驅動板塊強勢的細分產業（優先看有 `**` FDR 顯著標記、正 `季度 MEDIAN` 與正 `pace` 的族群），並關注右下象限剛冒頭的 `Early Turnaround` 產業。

---

## 4. 日常使用指令

所有指令皆於 `c:\Users\User\Documents\market_indicator` 目錄下執行 `.venv\Scripts\python.exe -m src.main --mode <mode>`：

| 模式（Mode） | 執行時機 | 功能說明 |
| :--- | :--- | :--- |
| `demo` | 隨時（免 API 金鑰） | 產生 2,256 檔模擬股票（260 天）並渲染 [site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html)。 |
| `bootstrap` | 初次建置一次 | 同步 Nasdaq Trader 與 SEC EDGAR SIC 分類（內建 `sec_sic_seed.csv.gz` 備援）、下載 200 個交易日 SIP 日線（`SPY`/`QQQ` 為 260 天）、抓取 S&P 500 收盤價並產出儀表板。 |
| `prelim` | 週一～五 ~16:19 ET | 抓取近 5 個交易日 Alpaca SIP 日線（已過 15 分鐘延遲）、計算分析與波段雷達、標記 `PRELIM` 並發佈儀表板。 |
| `eod` | 週一～五 ~21:37 ET | 重新抓取最新日線以納入盤後結算修正、取得官方 S&P 500 收盤價、覆寫為 `FINAL EOD`，並可選擇發送 Telegram/Discord 摘要（`--notify`）。 |
| `weekly-refresh` | 每週日 | 更新 Nasdaq Trader 股票名單、僅向 EDGAR 查詢新上市 CIK，並以 `adjustment=split` 重抓近 140 個交易日資料以消除拆股偏移。 |
| `render` | 隨時於本機執行 | 直接從本地 Parquet 檔重新計算分析、波段雷達與渲染 HTML，完全不呼叫外部 API。 |

常用參數：`--date YYYY-MM-DD`、`--days N`（覆寫 bootstrap 天數）、`--render-history N`（重繪最近 `N` 個歷史交易日進日期切換器）、`--reclassify`（重新套用更新後的 SIC／覆寫分類規則）、`--notify`、`--skip-health-guard`，以及 `--check-schedule`（CI 使用的狀態冪等排程守衛）。

---

## 5. 需要部署到雲端嗎？

**不需要——部署完全是選配。** 你有兩種運行方式：

1. **100% 本機 Windows 運行（免部署）：**
   - 手動或透過 **Windows 工作排程器（Task Scheduler）** 執行 `bootstrap`、`prelim`、`eod` 與 `weekly-refresh`。
   - 所有資料與頁面都存在本機 `data/` 與 [site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html)，雙擊 `site/index.html` 即可用瀏覽器檢視。
2. **GitHub 全自動免費雲端託管（\$0／月、免開電腦）：**
   - 將專案推送至 GitHub，設定 Secrets（`ALPACA_API_KEY`、`ALPACA_SECRET_KEY`、`SEC_USER_AGENT`）並開啟 **Settings → Pages → Source: GitHub Actions**。
   - [daily_monitor.yml](file:///c:/Users/User/Documents/market_indicator/.github/workflows/daily_monitor.yml) 會在每個美股收盤後自動執行（美東 `16:19` 初版、`21:37` 正式收盤、週日每週更新）。內建的**狀態冪等 `--check-schedule` 守衛**即使遇到 GitHub Actions 排程延遲數小時也不會漏跑，並會自動補齊最多 5 個遺漏交易日。
   - 歷史 Parquet 數據保存在預發佈 **GitHub Release（`data-latest`）** 的 `data-latest.tar.gz`（避免 Git 倉庫膨脹），並將 `site/`（含所有歷史 `YYYY-MM-DD/` 快照）自動部署至 GitHub Pages。

---

## 6. 程式碼架構深度導覽

### 目錄結構
```text
market_indicator/
├── config/
│   ├── settings.py                     # Pydantic-settings 設定與門檻參數
│   ├── sic_industry_map.csv            # 4 碼 SIC -> 59 產業對照表（3 層優先序）
│   ├── sec_sic_seed.csv.gz             # 內建公開 SEC SIC 種子表（5,535 檔；CI 403 備援）
│   └── ticker_industry_overrides.csv   # ADR／IPO 產業手動覆寫表
├── src/
│   ├── main.py                         # CLI、狀態排程守衛與主流程編排器
│   ├── ingest/
│   │   ├── rate_limit.py               # 執行緒安全 TokenBucketRateLimiter 與重試退避
│   │   ├── calendar_utils.py           # NYSE (XNYS) 交易日曆與 SIP 結算時間工具
│   │   ├── nasdaq_dir.py               # 免金鑰 Nasdaq Trader 股票池與正規／CEF 過濾
│   │   ├── sic_mapper.py               # 優先序 SIC 對應與代號標準化
│   │   ├── edgar_client.py             # 免金鑰 SEC EDGAR CIK->SIC、Parquet 快取與種子備援
│   │   ├── alpaca_client.py            # 批次抓取 Alpaca /v2/stocks/bars（SIP 結算截斷）
│   │   ├── sp500_client.py             # 三層 S&P 500 備援（^GSPC -> FRED CSV -> SPY 推估）
│   │   ├── storage.py                  # 原子寫入 Parquet 與 DuckDB Hive 分區查詢
│   │   ├── backfill.py                 # bootstrap、每日更新與每週拆股校準
│   │   └── demo_data.py                # 可重現的 2,256 檔模擬資料生成器
│   ├── analytics/
│   │   ├── features.py                 # DuckDB SQL 滾動視窗特徵 + Wilder ATR14 / EMA50
│   │   ├── breadth.py                  # Section 1-3 + Breadth Spread + MLI 區間 + 健康檢查
│   │   ├── swing_radar.py              # 10 年驗證 11 板塊 ETF 波段雷達 + L2D 選股引擎
│   │   └── industry.py                 # Section 4-5 + BH-FDR 校正 + 連勝天數 + 訊號分類
│   └── render/
│       ├── charts.py                   # Plotly 雙向脈衝圖、MLI 區間圖與輪動散佈圖
│       ├── html_report.py              # Jinja2 渲染、歷史存檔同步、summary.json 與 history.json
│       ├── notify.py                   # Telegram 與 Discord 摘要格式化與推播
│       └── templates/dashboard.html.j2 # 獨立單檔淺／深色模式、日期切換與列印 PDF 介面
└── tests/                              # 22 個 pytest 單元與端對端整合測試
```

### 關鍵工程細節
1. **股票池建置（`nasdaq_dir.py` → `edgar_client.py`）：**
   - `NasdaqDirectoryClient` 下載 `nasdaqlisted.txt` 與 `otherlisted.txt`，將股別標準化（如 `BRK B` → `BRK.B`），剔除特殊後綴（`$`、`+`、`=`、`^`、`-W`、`-P`、`-U`、`-R`）並過濾特別股、嬰兒債、票據與封閉式基金，同時保留 REITs。
   - `SecEdgarClient` 以 $\le 8\text{ req/sec}$ 僅針對未快取的 CIK 補齊 4 碼 SIC（寫入 `data/cik_sic_cache.parquet`），若雲端伺服器 IP 遇到 SEC HTTP `403` 則自動優雅退回使用內建 `config/sec_sic_seed.csv.gz`。`SicIndustryMapper` 依 `(priority, span)` 解析，並由 `ticker_industry_overrides.csv` 享有最終覆寫權。
2. **限流日線抓取（`alpaca_client.py` 與 `sp500_client.py`）：**
   - `AlpacaBarsClient` 每日更新採每批 100 檔、歷史回補採每批 25 檔（超過 370 天自動依日曆年切分）並完整走完 `next_page_token`。`_safe_end_iso()` 自動將 `end` 截斷至最後一個已結算的 NYSE 收盤時刻（`session_close + 16m`），符合 Alpaca Free Basic `feed=sip` 規範。
   - `Sp500Client` 先透過 `yfinance`（`^GSPC`）取得即時收盤，再合併免金鑰 FRED `fredgraph.csv?id=SP500`（`keep="last"`），確保官方 FRED 數據永遠優先。
3. **儲存、特徵工程與波段雷達（`storage.py`、`features.py`、`breadth.py`、`swing_radar.py`）：**
   - 日線以 Hive 分區 Zstd Parquet（`data/bars/year=YYYY/bars.parquet`）原子寫入儲存，透過 DuckDB 帶條件下推高效讀取。
   - `compute_stock_features()` 於單次 DuckDB SQL 視窗查詢內計算 `ret_1d`（附 12 日曆日缺口防呆）、`sma_20`、`sma_50`、`ret_5d`、`ret_21d`、`ret_63d` 與 `ret_63d_lag21`；`EMA_50` 與 `Wilder ATR_14` 則以 NumPy 精確計算。
   - `compute_daily_breadth()` 計算 `breadth_spread = pct_above_20d - pct_above_50d`；`compute_sector_swing_radar()` 嚴格按當日時間點計算 11 大板塊廣度、`Lift`、固定樣本 `Δlift`、`pace`、分類型態、10 年驗證操作訊號，以及過去 20 日成交額中位數篩選的 `L2D` 個股候選。
4. **資料健康守衛、歷史存檔與輸出（`breadth.py`、`html_report.py`、`main.py`）：**
   - `validate_health_guards()` 在發佈前強制檢查 `breadth_universe_n >= 1500` 及 `SPY`/`QQQ` 收盤有效，防止缺資料或假日誤寫蓋掉正常頁面。
   - 所有輸出依序寫入 `data/outputs/daily_breadth.parquet`、`data/outputs/daily_breadth.csv`、`data/outputs/industry_daily.parquet` 與 `data/outputs/reports/YYYY-MM-DD/` 歷史存檔，並完整同步至 `site/`（含 `index.html`、`summary.json`、`history.json` 及所有歷史日期子資料夾）。

# 美国披露主体代码对照

[开源目录](https://github.com/jadchaar/sec-cik-mapper) 的股票映射文件 [mappings.csv](https://raw.githubusercontent.com/jadchaar/sec-cik-mapper/main/mappings/stocks/mappings.csv) 于 2026-12-13 取回。按代码升序排列并统一换行，保留 9,713 个代码和 7,605 个申报人编号。原始文件 SHA256 为 `b235b6a929556f29c0a03dc086bd005e2c802aa3cf2e99e2323a58adf81bf2ad`，上游许可见 [LICENSE](LICENSE)。

取回时间不能用于推断上市状态、行业、当前交易场所、报价权限或历史时点的代码归属。目录含场外及无交易场所记录。研究旧事件必须回查原始披露。同一申报人可有多个证券代码，不能按公司名字或申报人编号合并报价。参见[美国证监会数据使用说明](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)。

更新需核对来源、取回日、授权和代码唯一性，同步更新版本、测试及本文。增量扩展另用服务端配置 `US_DIRECTORY_FILE` 和 `US_DIRECTORY_AS_OF`（同列名、完整覆盖、限制 10 MB、纯日期）。替换文件校验失败时使用内置版并提示。服务端可在已核实授权的前提下用 `US_RESEARCH_EOD` 指定逗号分隔的 `代码@十位申报人编号` 供登录成员按需查看本地收盘档案。默认关闭，不触发采集或供应商请求，不开放非核心池的期权或提醒。授权变更需重启服务。

## 业绩披露原件

`filings.csv` 是抽查后留存的四份 8-K 附件 99.1 季度数据。金额从百万美元换算为美元，每股收益为摊薄后美元值，均采用美国通用会计准则。时间为美国证监会受理时间，不能等同于市场首次获知的时刻。数据用于历史披露核对，不能证明当时系统已收录、捕获实际成交或能在该时点交易。

| 主体与财季 | 受理记录 | 季度表 |
| --- | --- | --- |
| 英伟达 2026 财年三季度 | [归档](https://www.sec.gov/Archives/edgar/data/1045810/000104581025000228/0001045810-25-000228-index.htm) | [原文](https://www.sec.gov/Archives/edgar/data/1045810/000104581025000228/q3fy26pr.htm) |
| 英伟达 2027 财年三季度 | [归档](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/0001045810-26-000088-index.htm) | [原文](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/q3fy27pr.htm) |
| 苹果 2025 财年四季度 | [归档](https://www.sec.gov/Archives/edgar/data/320193/000032019325000077/0000320193-25-000077-index.htm) | [原文](https://www.sec.gov/Archives/edgar/data/320193/000032019325000077/a8-kex991q4202509272025.htm) |
| 苹果 2026 财年四季度 | [归档](https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/0000320193-26-000024-index.htm) | [原文](https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/a8-kex991q4202609262026.htm) |

部署可通过 `US_FILINGS_FILE` 指定同列名的审定文件，采用同一口径和单位。每个归档编号只对应一行，需保留历次披露，勘误单独留档。校验代码、申报人、受理时区、附件和期间，文件异常显示回退状态。最新季度修订表读取[供应商的利润表](https://massive.com/docs/rest/stocks/fundamentals/income-statements)，遵照[字段迁移说明](https://massive.com/knowledge-base/article/what-fields-can-i-expect-from-massives-financials-api)独立展示。

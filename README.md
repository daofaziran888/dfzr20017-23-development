# 非遗文化传承保护平台

非遗传承人、保护单位和专家协作管理非遗项目申报、传承人认定、技艺记录、文化活动组织和濒危等级评估，确保每项非遗技艺得到系统性记录与活态传承。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/FundingControlView.vue 代办拨款与本轮核拨专用工作台
│   ├── src/data/modules.ts              20个业务模块配置（含代办拨款凭证、采购记录）
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/funding_control.py 代办凭证、轮次、核拨、评审关联与采购接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/funding_control.py 跨模块核拨不变量与事务编排
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          SQLite JSON 模块仓库与多模块事务
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 非遗项目 | `heritage_item` | 项目档案 | 项目名称、所属类别、申报地区 |
| 传承人名录 | `inheritor` | 传承人 | 姓名、代表技艺、传承谱系 |
| 技艺实录 | `skill_record` | 记录影像 | 关联项目、记录日期、记录形式 |
| 传习所 | `workshop` | 传习场所 | 场所名称、依托单位、学员容量 |
| 授徒记录 | `training` | 授徒台账 | 师傅姓名、徒弟姓名、传授技艺 |
| 展演活动 | `exhibition` | 活动方案 | 活动名称、展演形式、举办时间 |
| 田野调查 | `survey` | 调查报告 | 调查地点、调查对象、发现内容 |
| 濒危评估 | `endangerment` | 评估档案 | 评估项目、濒危等级、评估依据 |
| 专项经费 | `funding` | 经费拨付 | 拨款项目、拨付金额、用途说明 |
| 代办拨款凭证 | `proxy_voucher` | 授权凭证 | 拨款项目、保护地区、被授权人、可核拨用途、单笔金额上限、授权额度 |
| 采购记录 | `procurement` | 采购单 | 采购名称、采购内容、供应商、采购金额、关联核拨凭证 |
| 专家评审 | `audit` | 评审意见 | 评审项目、评审专家、评审结论 |
| 文献档案 | `documentation` | 文献条目 | 文献标题、文献类型、索引编号 |
| 修复保护 | `restoration` | 修复记录 | 修复对象、病害描述、修复方案 |
| 文创开发 | `product_dev` | 产品档案 | 产品名称、融入技艺、设计稿号 |
| 民俗节庆 | `festival` | 节庆安排 | 节庆名称、举办地点、时间安排 |
| 数字档案 | `digital_archive` | 数字化 | 源文件、格式转换、分辨率 |
| 合作交流 | `cooperation` | 合作协议 | 合作方、合作内容、签署日期 |
| 知识产权 | `rights` | 产权登记 | 权利类型、登记号、权利人 |
| 年度报告 | `annual_report` | 年报档案 | 报告年度、完成事项、资金使用 |

## 代办拨款与本轮核拨

前端导航进入“代办核拨”（`/funding-control`），可一键载入 A/B 同轮一笔情景：

- 甲笔：甲保护片区、用途“救急工料”、金额 80,000 元，关联有效代办凭证 `DBV-SCEN-A`。
- 乙笔：乙保护片区、原超出代办范围、金额 120,000 元，关联已确认专家评审 `AUDI-SCEN-B` 和本单单独同意 `RA-SCEN-B`。
- 轮次 `ROUND-A-B-20261204` 的 `允许笔数=1`。

主接口前缀为 `/api/funding-control`，并兼容 `/api/proxy-funding`、`/api/funding-proxy`、`/api/proxy_voucher`：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /scenario/seed` | 载入上述 A/B 情景，返回两笔申请与依据 ID |
| `GET /state` | 轮次、凭证、申请、收据、采购和汇总 |
| `POST /rounds` | 建立拨付轮次（`本轮笔数` 可设为 1） |
| `POST /vouchers` | 负责人签发代办凭证，锁定地区、用途、单笔上限和额度 |
| `POST /vouchers/{id}/revoke` | 撤销凭证；撤销后不能用于新核拨 |
| `GET /vouchers/{id}/reconciliation` | 按凭证核对历史收据、真实到账资金和采购 |
| `POST /requests` | 提交核拨待办并关联凭证/评审 |
| `POST /allocate` | 财务核拨；原子校验依据、占用轮次、生成收据与 `funding` 到账记录 |
| `POST /procurements` | 仅对已到账核拨开立采购，同凭证重复提交幂等返回原采购单 |
| `POST /rounds/rollover` | 将本轮落选且保留原依据的申请原样结转下一轮 |

`POST /allocate` 的关键请求体：

```json
{
  "request_id": 1,
  "voucher_id": 1,
  "财务经办人": "财务小王"
}
```

乙笔使用单独评审时传 `request_id`、`audit_id` 和 `approval_id`。服务在一个 SQLite 写事务中完成所有模块更新：授权按项目、保护地区、用途、单笔金额、剩余额度和被授权人校验；轮次以有效收据数计数；同申请重试或相同幂等键返回原收据，不重复消耗本轮权限。评审同意通过 `适用申请ID` 和评审项目绑定到本笔资金，不能转借。

统一资源接口也支持代办凭证：`GET/POST /api/proxy_voucher`、`POST /api/proxy_voucher/{id}/actions`（动作 `签发凭证`、`撤销凭证`）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

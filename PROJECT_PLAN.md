# План учебного проекта: Отказоустойчивый платёжный агрегатор (Zero-Downtime FinTech Lab)

![Отказоустойчивая платёжная архитектура](./docs/architecture.jpg)

## 1. Суть проекта
Рабочий стенд мини-агрегатора платежей в **Timeweb Cloud** с нулевым простоем, полным DevSecOps-циклом и мониторингом транзакций. Разворачивается одной командой (`terraform apply`) и полностью сносится (`terraform destroy`), чтобы не переплачивать за облако.

---

## 2. Стек и роли

| Компонент | Зачем нужен |
|---|---|
| **Terraform** | Создаёт всю инфраструктуру в Timeweb Cloud через API: приватную сеть (VPC), VPS Jenkins, Managed Kubernetes (2+ ноды), Load Balancer, PostgreSQL HA (2 БД), Kafka. |
| **GitHub + GHCR** | Код + бесплатный Docker Registry (`ghcr.io`) + webhook в Jenkins. |
| **Jenkins (DevSecOps)** | `Gitleaks` (секреты) → `Ruff` + `Pytest` → `Bandit` (SAST) → `Trivy` (образ) → миграции Alembic → Rolling Update + **авто-откат** → `OWASP ZAP` (DAST). |
| **Kubernetes (2+ ноды)** | Симметричные копии `payment-api` и `payment-worker` на обеих нодах: `PodAntiAffinity` (строго на разных серверах), `PDB` (`minAvailable: 1`), `HPA` (автомасштабирование при росте нагрузки), `Graceful Shutdown`. |
| **Load Balancer** | Единственный вход из интернета, шлёт трафик только на живые поды (`/ready`). |
| **PostgreSQL HA (2 БД)** | `Master (RW)` + синхронная `Replica (RO)` — при падении основной БД подтверждённые платежи не теряются. |
| **Apache Kafka** | Буфер-очередь платежей (`payments.created` / `payments.retry` / `payments.dlq`). Если внешний платёжный провайдер лёг — платежи не теряются, а допроходят автоматически. |
| **Prometheus + Grafana + Loki + Kafka UI + Alertmanager** | Метрики K8s, сети, транзакций (`RPS`, `5xx`), PostgreSQL, Kafka (`Consumer Lag`), Jenkins, **диска (`df -h`) и инодов (`df -i`)** + логи по `tx_id` + алерты в **Telegram**. |

---

## 3. Как проходит платёж (по шагам `① → ⑤`)

1. **① Клиент → Load Balancer → `payment-api` (Node 1 или Node 2):** приходит `POST /pay` с обязательным `Idempotency-Key`.
2. **② `payment-api` → PostgreSQL Master (→ синхр. Replica):** проверяет `UNIQUE(idempotency_key)` (защита от двойного списания) и пишет транзакцию со статусом `PENDING`.
3. **③ `payment-api` → Kafka (`payments.created`):** кладёт задачу в очередь и сразу отвечает клиенту `202 Accepted`.
4. **④ Kafka → `payment-worker` (Node 1 или Node 2):** воркер забирает задачу и стучится во **внешний шлюз (`mock-bank`)**.
5. **⑤ Результат:**
   * Шлюз ответил `200 OK` → статус в PostgreSQL меняется на `SUCCESS`.
   * Шлюз лёг / таймаут → задача уходит в `payments.retry` (повторы с паузой 5с → 15с → 30с), а после исчерпания попыток — в `payments.dlq` (`FAILED`). **Ни один платёж не теряется.**

---

## 4. DevSecOps пайплайн в Jenkins (`Jenkinsfile`)

```text
GitHub push → [1. Gitleaks: утечки секретов] → [2. Ruff + Pytest] → [3. SAST: Bandit]
            → [4. Docker Build + Trivy CVE → GHCR] → [5. Alembic DB Migrations]
            → [6. K8s Rolling Update + авто-откат kubectl rollout undo] → [7. DAST: OWASP ZAP]
```

* **Миграции обратно совместимые (Expand & Contract):** если миграция упала — деплой не идёт; если миграция прошла, а новый контейнер упал — откатываем только контейнер, старый `v1` спокойно работает с обновлённой БД.
* **Runbook при утечке токена (например, AWS):** 1) немедленно отозвать/перевыпустить ключ → 2) проверить аудит-логи (CloudTrail) → 3) вычистить историю Git (`git-filter-repo`) → 4) заблокировать повторение через `Gitleaks` + `pre-commit` + GitHub Push Protection.

---

## 5. 10 боевых сценариев для демо (что ломаем и фиксируем)

Все сценарии автоматизированы скриптом `tests/demo.sh` для быстрого показа на видео:

| № | Сценарий | Что делаем | Что показываем в демо |
|---|---|---|---|
| **1** | **Упала миграция БД** | Пушим битую SQL-миграцию | Jenkins останавливается на шаге миграций. Старый API работает, `5xx = 0%`. |
| **2** | **Сломан новый контейнер при обновлении** | Пушим сломанный `/ready` (`500`) | Трафик на битый под не идёт. Jenkins сам делает `kubectl rollout undo`. Простой: `0 сек`. |
| **3** | **Деплой под нагрузкой (Graceful Shutdown)** | 30 req/s + выкатка `v2` | `0` ошибок `502/504`, все начатые платежи корректно завершаются. |
| **4** | **Резкий рост нагрузки (HPA)** | Включаем всплеск трафика | Kubernetes HPA сам поднимает число подов `payment-api` с 2 до 5–6, затем возвращает обратно. |
| **5** | **Смерть пода / ноды** | `kubectl delete pod` под нагрузкой | Балансировщик мгновенно гонит трафик на вторую ноду, K8s поднимает замену, алерт в Telegram. |
| **6** | **Двойное списание (Double Spending)** | 10 параллельных `POST /pay` с одним `Idempotency-Key` | В БД ровно **1** транзакция, повторные получают идемпотентный ответ. |
| **7** | **Падение внешнего шлюза (`mock-bank`)** | `POST /admin/break` + 50 платежей → «чиним» шлюз | API не падает, очередь видна в Kafka UI и Grafana (`Consumer Lag`) + алерт в Telegram; после оживления все 50 платежей становятся `SUCCESS`. |
| **8** | **Падение основной БД PostgreSQL** | Failover Master → Replica | Переключение на резервную БД без потери подтверждённых транзакций. |
| **9** | **Утечка AWS-токена** | Коммитим фейковый `AKIA...` ключ | `Gitleaks` в Jenkins мгновенно блокирует сборку и деплой. |
| **10** | **Переполнение инодов (`df -i`)** | Генерим пачку мелких пустых файлов | `df -h` почти не меняется, но в Grafana растёт `Inodes Usage` и в Telegram прилетает алерт `HostOutOfInodes`. |

---

## 6. Структура репозитория

```text
fintech-devops-lab/
├── PROJECT_PLAN.md              # Этот план
├── DEMO_SCRIPT.md               # Текст Марии + пошаговый сценарий 4-минутного видео-демо
├── docs/architecture.jpg        # Пошаговая схема архитектуры
├── terraform/                   # VPC, K8s (2+ ноды), Postgres HA, Kafka, Load Balancer, Jenkins VPS
├── app/
│   ├── payment-api/             # FastAPI: /pay, /health, /ready, /metrics, Graceful Shutdown
│   ├── payment-worker/          # Kafka consumer + retry + DLQ
│   ├── mock-bank/               # Фейковый внешний платёжный шлюз с рубильником поломки
│   └── migrations/              # Обратно совместимые миграции Alembic
├── k8s/                         # Deployments (AntiAffinity, PDB, HPA), Services, Ingress, Migration Job
├── monitoring/                  # Дашборды Grafana (включая df -h / df -i) + алерты Telegram
├── Jenkinsfile                  # DevSecOps: Gitleaks → Lint/Test → SAST → Trivy → Migrate → Deploy/Rollback → DAST
├── docker-compose.yml           # Локальный запуск для быстрой проверки
└── tests/
    ├── load_test.py             # Нагрузка + тест двойных списаний + zero-downtime
    └── demo.sh                  # Быстрый запуск демо-сценариев одной командой
```

---

## 7. Дорожная карта (1–2 дня)
1. **Этап 1 (2–3 ч):** `payment-api`, `payment-worker`, `mock-bank`, Alembic + локальный `docker-compose.yml`.
2. **Этап 2 (2–3 ч):** Terraform для Timeweb Cloud + поднятие всех ресурсов (`terraform apply`).
3. **Этап 3 (1–2 ч):** GitHub + GHCR + Jenkins + Webhook + Credentials.
4. **Этап 4 (3–4 ч):** K8s-манифесты (`AntiAffinity`, `PDB`, `HPA`, `Graceful Shutdown`) + `Jenkinsfile` (DevSecOps) + `Prometheus/Grafana/Loki/Kafka UI/Telegram`.
5. **Этап 5 (1–2 ч):** Прогон сценариев, запись 4-минутного видео-демо, `terraform destroy`.

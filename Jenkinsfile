pipeline {
    agent any

    environment {
        REGISTRY      = "ghcr.io/alexandra-seredkina/fintech-devops-lab"
        K8S_NAMESPACE = "fintech"
        IMAGE_TAG     = "build-${env.BUILD_NUMBER}"
        PROD_API_URL  = "http://212.113.117.190:32524"
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '15'))
    }

    stages {
        stage('1. Secret Detection (Gitleaks)') {
            steps {
                sh '''
                    echo ">>> Scanning repository for leaked secrets (AWS keys, tokens, passwords)..."
                    gitleaks detect --source . --redact --no-banner --verbose
                '''
            }
        }

        stage('2. Lint & Unit Tests') {
            steps {
                sh '''
                    docker run --rm --volumes-from fintech-jenkins -w "$PWD" python:3.12-slim bash -c "
                        pip install --no-cache-dir -q ruff pytest httpx -r app/payment-api/requirements.txt &&
                        ruff check app tests &&
                        pytest -v tests/test_api.py
                    "
                '''
            }
        }

        stage('3. SAST (Bandit)') {
            steps {
                sh '''
                    docker run --rm --volumes-from fintech-jenkins -w "$PWD" python:3.12-slim bash -c "
                        pip install --no-cache-dir -q bandit &&
                        bandit -r app/ -ll -ii
                    "
                '''
            }
        }

        stage('4. Build, Trivy Scan & Push (GHCR)') {
            steps {
                withCredentials([usernamePassword(
                    credentialsId: 'ghcr-credentials',
                    usernameVariable: 'GHCR_USER',
                    passwordVariable: 'GHCR_TOKEN'
                )]) {
                    sh '''
                        echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin

                        for svc in payment-api payment-worker mock-bank; do
                            IMAGE="${REGISTRY}/${svc}:${IMAGE_TAG}"
                            LATEST="${REGISTRY}/${svc}:latest"

                            docker build -t "$IMAGE" -t "$LATEST" "app/${svc}"
                            trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 0 "$IMAGE"
                            docker push "$IMAGE"
                            docker push "$LATEST"
                        done
                    '''
                }
            }
        }

        stage('5. DB Migrations (Alembic)') {
            steps {
                withCredentials([file(credentialsId: 'k8s-kubeconfig', variable: 'KUBECONFIG')]) {
                    sh '''
                        kubectl apply -f k8s/namespace.yaml
                        kubectl delete job payment-db-migrate -n ${K8S_NAMESPACE} --ignore-not-found=true

                        sed "s|IMAGE_TAG|${IMAGE_TAG}|g" k8s/migration-job.yaml | kubectl apply -f -

                        echo ">>> Waiting for Alembic DB migration job..."
                        if ! kubectl wait --for=condition=complete job/payment-db-migrate -n ${K8S_NAMESPACE} --timeout=90s; then
                            echo ">>> MIGRATION FAILED! Logs:"
                            kubectl logs job/payment-db-migrate -n ${K8S_NAMESPACE} || true
                            echo ">>> Aborting pipeline before touching production pods (0s downtime)."
                            exit 1
                        fi
                    '''
                }
            }
        }

        stage('6. Zero-Downtime Deploy & Auto-Rollback') {
            steps {
                withCredentials([file(credentialsId: 'k8s-kubeconfig', variable: 'KUBECONFIG')]) {
                    sh '''
                        kubectl apply -f k8s/mock-bank.yaml
                        kubectl apply -f k8s/payment-api.yaml
                        kubectl apply -f k8s/payment-worker.yaml

                        kubectl set image deployment/payment-api \
                            payment-api=${REGISTRY}/payment-api:${IMAGE_TAG} -n ${K8S_NAMESPACE}
                        kubectl set image deployment/payment-worker \
                            payment-worker=${REGISTRY}/payment-worker:${IMAGE_TAG} -n ${K8S_NAMESPACE}

                        echo ">>> Checking Rolling Update readiness (auto-rollback on failure)..."
                        if ! kubectl rollout status deployment/payment-api -n ${K8S_NAMESPACE} --timeout=75s; then
                            echo ">>> NEW CONTAINER UNHEALTHY! Executing automatic rollback..."
                            kubectl rollout undo deployment/payment-api -n ${K8S_NAMESPACE}
                            kubectl rollout undo deployment/payment-worker -n ${K8S_NAMESPACE}
                            kubectl rollout status deployment/payment-api -n ${K8S_NAMESPACE} --timeout=60s
                            exit 1
                        fi

                        kubectl rollout status deployment/payment-worker -n ${K8S_NAMESPACE} --timeout=60s
                    '''
                }
            }
        }

        stage('7. DAST (OWASP ZAP Baseline)') {
            when {
                expression { return env.PROD_API_URL != null && env.PROD_API_URL.trim() != '' }
            }
            steps {
                sh '''
                    mkdir -p zap-reports
                    docker run --rm --volumes-from fintech-jenkins -w "$PWD/zap-reports" ghcr.io/zaproxy/zaproxy:stable \
                        zap-baseline.py -t "${PROD_API_URL}/health" -r zap-report.html || true
                '''
                archiveArtifacts artifacts: 'zap-reports/zap-report.html', allowEmptyArchive: true
            }
        }
    }

    post {
        success {
            echo "Pipeline succeeded: ${IMAGE_TAG} deployed cleanly with zero downtime."
        }
        failure {
            echo "Pipeline failed at stage — production remained protected."
        }
    }
}

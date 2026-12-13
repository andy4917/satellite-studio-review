"""Review a specific set of HyP3 jobs and track downloads for that submission."""
from collections import Counter

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit

from . import hyp3_api as api


SUBMISSION_BATCH_SIZE = 200


def reserved_definitions(run):
    """Block every potentially posted pair, including batches with uncertain replies."""
    definitions = run['definitions']
    if 'attempted_count' in run:
        count = run['attempted_count']
        if type(count) is int and 0 <= count <= len(definitions):
            return definitions[:count]
    else:
        # Earlier journals recorded the starting offset immediately before each POST.
        # Without that evidence we cannot safely release any pair for a second POST.
        offset = run.get('attempted_offset')
        if type(offset) is int and 0 <= offset < len(definitions) and offset % SUBMISSION_BATCH_SIZE == 0:
            return definitions[:offset + SUBMISSION_BATCH_SIZE]
    return definitions


def submission_reservations(runs):
    """Keep uncertain attempts reserved. Release a confirmed failure only for its exact request."""
    by_account = {}
    for run in runs:
        account = run.get('account') or ''
        blocked = by_account.setdefault(account, set())
        attempts = reserved_definitions(run)
        acknowledged = run.get('auto_download', run).get('accepted_ids')
        if acknowledged is None and len(run['jobs']) == len(attempts):
            # Old completed batches kept the returned jobs without a separate ID list.
            acknowledged = [job['job_id'] for job in run['jobs']]
        accepted = set(acknowledged or [])
        jobs_by_pair = {}
        attempts_by_pair = Counter((job['job_type'], tuple(sorted(job['job_parameters'].get('granules', []))))
                                   for job in attempts)
        if account and accepted and run.get('uncertain') is False:
            for job in run['jobs']:
                params = job.get('job_parameters')
                if (isinstance(params, dict) and isinstance(params.get('granules'), list)
                        and job.get('user_id') == account and job.get('name') == run['name']):
                    key = (job.get('job_type'), tuple(sorted(params['granules'])))
                    jobs_by_pair.setdefault(key, []).append(job)
        for definition in attempts:
            params = definition['job_parameters']
            key = (definition['job_type'], tuple(sorted(params.get('granules', []))))
            matches = jobs_by_pair.get(key, [])
            if len(matches) == 1 and attempts_by_pair[key] == 1:
                job = matches[0]
                # ASF can expand omitted parameters to defaults in a response.
                if (job['job_id'] in accepted and job.get('status_code') == 'FAILED'
                        and all(job['job_parameters'].get(k) == v for k, v in params.items() if k != 'granules')):
                    continue
            blocked.add(api.fingerprint(definition))
    return by_account


class SubmissionReview(QWidget):
    confirmed = Signal(bool)
    cancelled = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(85)
        self.details.setProperty('localeKeep', True)
        layout.addWidget(self.summary)
        layout.addWidget(self.details)
        row = QHBoxLayout()
        self.with_download = QPushButton()
        self.only = QPushButton()
        self.cancel = QPushButton()
        self.with_download.clicked.connect(lambda: self.confirmed.emit(True))
        self.only.clicked.connect(lambda: self.confirmed.emit(False))
        self.cancel.clicked.connect(self.cancelled)
        for button in (self.with_download, self.only, self.cancel):
            row.addWidget(button)
        layout.addLayout(row)
        self.hide()

    def present(self, language, definitions, user, cost, destination):
        if language == 'ko':
            self.summary.setText(f"ASF {user['user_id']} · 선택한 간섭쌍 {len(definitions):,}개 · "
                                 f"예상 {cost:g} 크레딧 / 잔여 {user['remaining_credits']:g}\n"
                                 f"현재 다운로드 폴더: {destination}")
            labels = ('제출 및 완료 시 다운로드', '처리만 제출', '취소')
        else:
            self.summary.setText(f"ASF {user['user_id']} · {len(definitions):,} interferogram pairs · "
                                 f"{cost:g} estimated credits / {user['remaining_credits']:g} available\n"
                                 f"Current download folder: {destination}")
            labels = ('Submit and download when ready', 'Submit for processing only', 'Cancel')
        for button, label in zip((self.with_download, self.only, self.cancel), labels):
            button.setText(label)
        self.details.setPlainText('\n'.join(
            ' → '.join(job['job_parameters']['granules']) for job in definitions))
        self.show()


def outstanding_ids(run, project_id, account):
    policy = run.get('auto_download')
    if not isinstance(policy, dict) or not account or not project_id:
        return set()
    if policy.get('account') != account or policy.get('project_id') != project_id:
        return set()
    accepted = set(policy.get('accepted_ids', []))
    # Older versions marked every job handled even when no local queue record was saved.
    if policy.get('queue_failed'):
        return accepted
    return accepted - set(policy.get('handled_ids', []))


def ready_for_run(run, allowed_ids, verified_jobs, recorded_results):
    """Only exact IDs returned by this submission can generate automatic transfers."""
    tasks, handled = [], set()
    for job_id in allowed_ids:
        job = verified_jobs.get(job_id)
        if not job or job.get('name') != run['name']:
            continue
        status = job.get('status_code')
        if status not in ('SUCCEEDED', 'FAILED'):
            continue
        if status == 'FAILED':
            handled.add(job_id)
            continue
        availability = api.availability(job)
        if availability['state'] == 'No result':
            # ASF can publish the output metadata after the status transition.
            continue
        handled.add(job_id)
        for task in api.result_tasks([job], run['auto_download']['account']):
            if task['result_id'] not in recorded_results:
                task['search_aoi'] = run.get('search_aoi') or ''
                tasks.append(task)
    return tasks, handled

from apps.analysis.app.ports.output import Recorder
from core import metrics


class CoreRecorder(Recorder):
    def record(self, kind: str, **props: object) -> None:
        metrics.record(kind, **props)

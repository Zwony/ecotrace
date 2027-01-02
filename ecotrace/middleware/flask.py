import time
import logging
from typing import TYPE_CHECKING, Any, Optional

# Diagnostic logging facility for middleware-level events.
logger = logging.getLogger("ecotrace.middleware")

if TYPE_CHECKING:
    from flask import Response, request
else:
    try:
        from flask import Response, request
    except ImportError:
        request = None
        Response = Any

from ecotrace.core import EcoTrace

class EcoTraceFlask:
    """Flask extension for tracking carbon emissions per request.
    
    Injects 'X-Eco-Carbon-Emitted' and 'X-Eco-Duration' headers into every response.
    
    Args:
        app: The Flask application.
        ecotrace_instance: Optional initialized EcoTrace instance. If not provided,
            it creates one quietly.
        log_to_csv: Whether to log each request to the ecotrace_log.csv. Default False.
    """
    def __init__(self, app=None, ecotrace_instance: Optional[EcoTrace] = None, log_to_csv: bool = False):
        if request is None:
            msg = "EcoTraceFlask requires 'flask' to be installed. Run: pip install ecotrace[web] or pip install flask"
            logger.error(msg)
            # We don't raise ImportError here to allow the extension to be initialized 
            # if flask is missing locally (e.g. during static analysis), but it will 
            # fail on init_app.
        
        self.ecotrace = ecotrace_instance or EcoTrace(quiet=True, check_updates=False)
        self.log_to_csv = log_to_csv
        
        if app is not None:
            self.init_app(app)
            
    def init_app(self, app):
        """Initializes the extension with the Flask app."""
        if request is None:
             raise ImportError("flask is required to use EcoTraceFlask.")

        app.before_request(self._before_request)
        app.after_request(self._after_request)
        app.teardown_request(self._teardown_request)

    def _before_request(self):
        """Pre-request instrumentation hook to initialize monitoring state."""
        if request is not None:
            request.environ['ecotrace_start_time'] = time.perf_counter()
        self.ecotrace._start_cpu_monitor()

    def _stop_request_monitor(self):
        """Stops this request's monitor and returns its start time.

        Returns None if this request did not start one, which happens when an
        earlier before_request hook answered it. The monitor is shared, so
        stopping it then would end the measurement of another request.
        """
        start_time = request.environ.pop('ecotrace_start_time', None) if request is not None else None
        if start_time is not None:
            self.ecotrace._stop_cpu_monitor()
        return start_time

    def _teardown_request(self, exc=None):
        """Stops the monitor when an exception kept after_request from running."""
        self._stop_request_monitor()

    def _after_request(self, response: Response) -> Response:
        """Post-request teardown hook to snapshot and resolve carbon metrics."""
        start_time = self._stop_request_monitor()
        if start_time is None:
            return response

        end_time = time.perf_counter()
        duration = end_time - start_time
        
        try:
            avg_cpu = self.ecotrace._get_avg_cpu_in_range(start_time, end_time)
            carbon_emitted = self.ecotrace._compute_carbon(
                self.ecotrace.cpu_info['tdp'], avg_cpu, duration
            )
            
            # Inject headers for client-side visibility
            response.headers["X-Eco-Carbon-Emitted"] = f"{carbon_emitted:.8f}g"
            response.headers["X-Eco-Duration"] = f"{duration:.4f}s"
            
            if self.log_to_csv:
                func_name = f"{request.method} {request.path}"
                self.ecotrace._accumulate_carbon(carbon_emitted, func_name, duration, avg_cpu)
                
        except Exception as e:
            # Objective: Never crash the main request cycle if measurement fails
            logger.debug(f"EcoTrace measurement failed: {e}")
            
        return response

# /* --- Hybrid End of File / Dosya Sonu --- */ #
# // EcoTrace Flask Middleware Integration // #

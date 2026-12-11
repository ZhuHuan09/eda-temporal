# Basic HTTPModel transport copied verbatim except explicit reasoning_effort=low.
import copy,json,os,time,urllib.request,urllib.error
from urllib.parse import urlsplit,urlunsplit
from commitment_distill.analog.trajectory import Reply,ModelCallError,response_record
from commitment_distill.analog.trajectory_log import utc_now
class HTTPModel:
    """OpenAI-compatible endpoint with complete JSON responses and retry records."""
    def __init__(self, endpoint, model, credential_env, timeout=90, *, temperature=0):
        if not endpoint.startswith("https://") or not model:
            raise ValueError("explicit HTTPS endpoint and served model required")
        if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
            raise ValueError("temperature must be a finite number in [0,2]")
        self.temperature = temperature
        self.endpoint = endpoint
        self.model = model
        self.credential_env = credential_env
        self.timeout = timeout

    def __call__(self, messages, max_tokens):
        payload = dict(model=self.model, messages=copy.deepcopy(messages),
                       temperature=self.temperature, max_tokens=max_tokens,
                       response_format={"type": "json_object"}, reasoning_effort="low")
        address = urlsplit(self.endpoint)
        # Query strings and authorization headers are deliberately outside the log.
        endpoint = urlunsplit((address.scheme, address.netloc.rsplit("@", 1)[-1], address.path, "", ""))
        exchange = dict(capture="http_json", request=dict(endpoint=endpoint, payload=payload),
                        attempts=[])
        try:
            request = urllib.request.Request(
                self.endpoint, data=json.dumps(payload).encode(),
                headers={"Authorization": "Bearer " + os.environ[self.credential_env],
                         "Content-Type": "application/json"})
        except Exception as error:
            raise ModelCallError("teacher request setup failed", exchange) from error

        for attempt in range(2):
            record = dict(attempt=attempt, started_at=utc_now())
            exchange["attempts"].append(record)
            started = time.monotonic()
            retry = False
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    record["response"] = response_record(response.read(), response.status)
                break
            except urllib.error.HTTPError as error:
                record["response"] = response_record(error.read(), error.code)
                record["error_type"] = type(error).__name__
                retry = attempt == 0 and error.code in (429, 500, 502, 503, 504)
                if not retry:
                    raise ModelCallError(f"teacher HTTP status {error.code}", exchange) from None
            except urllib.error.URLError as error:
                record["error_type"] = type(error).__name__
                retry = attempt == 0
                if not retry:
                    raise ModelCallError("teacher transport failed", exchange) from None
            except Exception as error:
                record["error_type"] = type(error).__name__
                raise ModelCallError("teacher transport failed", exchange) from None
            finally:
                record.update(ended_at=utc_now(), duration_seconds=time.monotonic() - started)
            if retry:
                continue

        try:
            obj = record["response"]["json"]
            usage = obj["usage"]
            served = obj["model"]
            if served != self.model:
                raise ValueError("served model differs from frozen model identifier")
            return Reply(obj["choices"][0]["message"]["content"],
                         usage["prompt_tokens"], usage["completion_tokens"], served, exchange,
                         obj["choices"][0].get("finish_reason"), copy.deepcopy(usage))
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ModelCallError("invalid teacher response: " + type(error).__name__, exchange) from None

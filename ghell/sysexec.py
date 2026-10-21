"""1층 실행: 셸 없이 argv/파이프라인을 실행하고 출력을 잘라서 돌려준다."""

import subprocess

from . import config, policy


def run_read(pipeline):
    """pipeline: [[argv], [argv], ...]. 모든 단계가 조회 허용이어야 실행한다."""
    pol = config.load()["policy"]
    for stage in pipeline:
        why = policy.check_read(stage)
        if why:
            raise policy.Denied(f"{' '.join(stage[:3])}: {why}")
    env = policy.safe_env()
    procs = []
    prev = subprocess.DEVNULL
    try:
        for i, stage in enumerate(pipeline):
            last = i == len(pipeline) - 1
            p = subprocess.Popen(stage, stdin=prev, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE if last else subprocess.DEVNULL,
                                 env=env)
            if prev not in (subprocess.DEVNULL, None):
                prev.close()
            prev = p.stdout
            procs.append(p)
        out, err = procs[-1].communicate(timeout=pol["timeout"])
        for p in procs[:-1]:
            p.wait(timeout=5)
    except FileNotFoundError as e:
        raise policy.Denied(f"프로그램을 찾을 수 없습니다: {e.filename}")
    except subprocess.TimeoutExpired:
        for p in procs:
            p.kill()
        raise policy.Denied(f"{pol['timeout']}초 안에 끝나지 않아 중단했습니다")
    limit = pol["max_output"]
    text = out.decode("utf-8", "replace")
    truncated = len(text) > limit
    if truncated:
        text = text[:limit] + f"\n…(출력 {len(out)}바이트 중 앞부분만)"
    return {
        "exit_code": procs[-1].returncode,
        "stdout": text,
        "stderr": err.decode("utf-8", "replace")[-2000:],
        "truncated": truncated,
    }


def run_approved(argv):
    """사용자가 승인한 변경 명령. 사용자 터미널에 입출력을 그대로 연결해 실행한다."""
    return subprocess.run(argv).returncode

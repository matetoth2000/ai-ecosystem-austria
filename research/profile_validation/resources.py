"""Prompt and configuration selection for historical profile studies."""
from pathlib import Path

from ai_ecosystem.profiling import contract, packages


def prompt_and_schema(contract_id=contract.CONTRACT_VERSION):
    if contract_id == contract.PILOT_FIX_CONTRACT_VERSION:
        return contract.prompt_and_schema(contract_id)
    if contract_id not in {contract.CONTRACT_VERSION, contract.REVISED_CONTRACT_VERSION, contract.SCOPED_CONTRACT_VERSION}:
        raise ValueError(f"Unsupported profile contract: {contract_id}")
    return contract.read_prompt(Path(__file__).parent / "prompts", contract_id)


def load_config(root, path=None):
    return packages.load_config(root, path or root / "research/profile_validation/config/company_ai_profile_pilot_v2.yaml")

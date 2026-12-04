# ----------------------------
# Registry & Decorator
# src/sandbox_workflow/models_registry.py
# ----------------------------
MODELS_REGISTRY = {}

def register_model(key):
    def decorator(cls):
        MODELS_REGISTRY[key.upper()] = cls
        return cls
    return decorator


def load_model_registry():
    import sandbox_workflow.models.lstm
    import sandbox_workflow.models.nom
    import sandbox_workflow.models.cfe
    import sandbox_workflow.models.topmodel
    import sandbox_workflow.models.pet
    import sandbox_workflow.models.sacsma
    import sandbox_workflow.models.casam
    import sandbox_workflow.models.snow17
    import sandbox_workflow.models.troute
    import sandbox_workflow.models.sft
    import sandbox_workflow.models.smp
    import sandbox_workflow.models.dhbv

    return MODELS_REGISTRY

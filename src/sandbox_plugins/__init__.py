from ngen.cal import hookimpl
from ngen.cal.meta import JobMeta
from sandbox_workflow.pyarrow_exit import register_pyarrow_s3_shutdown

# Avoid a crash at exit from pyarrow 11 after ngen-cal reads or writes parquet.
register_pyarrow_s3_shutdown()

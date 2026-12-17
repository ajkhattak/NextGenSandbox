from sandbox_workflow.pyarrow_exit import register_pyarrow_s3_shutdown

# Avoid a crash at exit from pyarrow 11 after reading or writing parquet.
register_pyarrow_s3_shutdown()

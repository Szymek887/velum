def test_package_exposes_version():
    import velum_engine

    assert velum_engine.__version__ == "0.1.0"

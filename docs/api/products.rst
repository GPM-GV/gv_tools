Metadata, products, and adapters
================================

Instrument identity and deployment metadata
-------------------------------------------

.. autoclass:: gv_tools.metadata.InstrumentMetadata
   :members:

Normalized product validation
-----------------------------

.. autofunction:: gv_tools.products.validate_product

Adapter registration and construction
-------------------------------------

All-in-one station and Parsivel adapters implement
:class:`gv_tools.io.InstrumentAdapter`. See :doc:`../architecture` for
adding an adapter and :doc:`../metadata` for the normalized product contract.
The built-in registration keys are ``lufft_ws800``, ``metone_aio``,
``parsivel``, and ``rm_young_aio``. Use :func:`gv_tools.io.available_adapters`
to inspect the registry and :func:`gv_tools.io.create_adapter` to create
an adapter with deployment metadata.

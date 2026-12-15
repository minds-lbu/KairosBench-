package com.erp.inventory.domain.port;

import com.erp.inventory.domain.model.DocumentNumber;
import com.erp.inventory.domain.model.MaterialDocument;

import java.util.Optional;

/** Outbound port for the append-only material-document ledger. */
public interface MaterialDocuments {
    MaterialDocument save(MaterialDocument document);
    Optional<MaterialDocument> byNumber(DocumentNumber number);
}

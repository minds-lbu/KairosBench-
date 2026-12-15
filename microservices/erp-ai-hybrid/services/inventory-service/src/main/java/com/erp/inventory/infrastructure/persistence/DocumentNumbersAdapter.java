package com.erp.inventory.infrastructure.persistence;

import com.erp.inventory.domain.model.DocumentNumber;
import com.erp.inventory.domain.port.DocumentNumbers;
import org.springframework.stereotype.Repository;

/**
 * Adapter implementing {@link DocumentNumbers} over a database number range.
 *
 * <p>Numbers are prefixed by kind so a document number is self-describing in a trace
 * or a log line, the way an ERP number range is: {@code 49...} for material documents,
 * which is the only kind this allocator issues today.
 */
@Repository
public class DocumentNumbersAdapter implements DocumentNumbers {

    private static final String PREFIX = "49";

    private final DocumentNumberJpaRepo repo;

    DocumentNumbersAdapter(DocumentNumberJpaRepo repo) { this.repo = repo; }

    @Override public DocumentNumber next() {
        JpaDocumentNumber allocated = repo.save(new JpaDocumentNumber());
        return new DocumentNumber(PREFIX + String.format("%08d", allocated.id));
    }
}

# Change Impact Analysis — Technique Registry

Algorithms and techniques for answering "how hard is it to make a correct change?" Each entry records: what it does, the source paper/tool, implementation status, and evaluation criteria.

## Implemented

### 1. Blast Radius (filename reference count)

Count text references to each filename across scannable files. The custom `scripts/blast_radius.py` function `compute_blast_radius()` finds config-to-code references across languages, including ones AST tools miss.

Substring matching can confuse `test.py` with `pytest.py` or count a mention in docs as a reference. To evaluate coverage, rename a file and check whether the scan flags every stale reference.

### 2. Temporal Coupling (Jaccard similarity on git co-changes)

Find pairs of files that change together in Git history. Zimmermann et al. (2005), “Mining Version Histories to Guide Software Changes,” describes the method. Noise filters come from CodeScene.

`coupling(A,B) = co_changes(A,B) / (changes(A) + changes(B) - co_changes(A,B))`

`compute_temporal_coupling()` in `scripts/blast_radius.py` finds implicit coupling missed by static analysis. It needs enough commits and only covers pairs. Evaluate it on historical PRs with follow-up fixes by checking whether it would have flagged the missing files.

### 3. CIRank (PageRank weighted by co-change frequency)

Run PageRank over a dependency graph weighted by co-change counts. Wang et al. (2014), “Network-Based Analysis of Software Change Propagation,” reported correlations of 0.52–0.81 with actual propagation.

`compute_criticality()` in `scripts/blast_radius.py` ranks files by how far their changes spread. The ranking is static. Check whether the top-ranked files cause the most follow-up changes in Git history.

### 4. Naming Entropy (Shannon entropy per directory)

Classify filenames by conventions such as kebab, snake and camel case, then compute entropy. Yakubov et al. (2025) measured 34.2% versus 16.6% exact match for LLM accuracy under different naming conditions.

`compute_naming_entropy()` in `scripts/blast_radius.py` quickly identifies rename candidates. It measures names only, and some mixes are intentional, such as dotfiles versus scripts. Check whether lower entropy correlates with fewer naming mistakes.

### 5. Personalized PageRank (context-aware criticality)

Personalize PageRank around the files being edited. Aider's 2023 repomap uses NetworkX personalized PageRank and reports 4.3–6.5% context-window utilization versus 54–70% for iterative search.

`pr_review()` calls `_personalized_pagerank()` in `scripts/blast_radius.py`. Editing `ruff.toml` raises its score from 0.059 to 0.281. Results are sensitive to the current 100:1 weighting. Compare with static CIRank on the same changes to see which better ranks the files actually needed.

### 6. Python AST Import Graph

Use Python's `ast` module to turn `import` and `from ... import ...` statements into dependency edges. `_extract_python_imports()` feeds `_build_dependency_graph()` in `scripts/blast_radius.py`. Tree-sitter and Depwire cover multiple languages.

The Python graph resolves `import manifest_schema` to `scripts/manifest_schema.py` more precisely than grep. It skips ambiguous stems and dynamic imports such as `importlib.import_module`. Check which import-chain dependencies it finds that grep misses.

## Planned — To Implement and Evaluate

### 7. Multi-file Association Rules (Apriori algorithm)

Mine rules such as “when A and B change, C usually changes too.” Zimmermann et al. (2005) used ROSE. Agrawal and Srikant (1994) described Apriori.

This is unimplemented, estimated at about 80 lines and useful with more Git history. It could find recurring groups such as the Dockerfile, `.mega-linter-default.yml` and plugin YAML. Compare precision and recall with pairwise Jaccard on historical multi-file commits.

### 8. Conceptual Coupling (TF-IDF / LSI on file contents)

Measure conceptual coupling through shared identifiers, comments and variable names. Kagdi, Gethers and Poshyvanyk (2013) reported a 14–21% F-measure improvement when combining conceptual, temporal and structural signals.

This is unimplemented, estimated at about 50 lines with scikit-learn TF-IDF or term frequency. Evaluate file pairs with high conceptual similarity, zero blast radius and zero temporal coupling to see whether they are related.

### 9. Topology Analysis (fan-in, fan-out, bridge nodes)

Use graph topology to find fan-in hubs, fan-out authorities and bridges between clusters. See Robillard (2008), “Topology Analysis of Software Dependencies,” ACM TOSEM.

This is unimplemented, estimated at about 30 lines with NetworkX centrality functions. It could identify the sole connection between CI and scripts. Check whether bridge nodes correlate with cross-module breakage.

### 10. Transformer + Program Dependence Graphs

**What:** Neural embeddings of code combined with program dependence graphs for deep semantic understanding. **Source:** Recent 2024 papers on combining LLMs with static analysis. **Implementation status:** Out of scope for now. Research frontier. **Expected improvement:** Unknown — would need evaluation against simpler techniques.

## Evaluation Framework

For each technique, measure against historical git data:

1. **Precision:** Of the files flagged, how many actually needed changing?
2. **Recall:** Of the files that actually needed changing, how many were flagged?
3. **Latency:** How fast does the analysis run?
4. **Signal overlap:** Does this technique find things the others don't?

The compound metric remains: `change_difficulty = blast_radius + coupling + criticality + entropy` Each new technique either improves an existing signal or adds a new orthogonal one.

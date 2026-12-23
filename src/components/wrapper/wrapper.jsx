import React, { useState, useEffect } from 'react';
import { connect } from 'react-redux';
import {
  BrowserRouter as Router,
  MemoryRouter,
  Switch,
  Route,
} from 'react-router-dom';
import classnames from 'classnames';
import { isRunningLocally, sanitizedPathname } from '../../utils';
import { isBackendAvailable } from '../../utils/data-source';
import { getVersion } from '../../utils';
import FeatureHints from '../feature-hints';
import GlobalToolbar from '../global-toolbar';
import FlowChartWrapper from '../flowchart-wrapper';
import WorkflowWrapper from '../workflow-wrapper';
import SettingsModal from '../settings-modal';
import UpdateReminder from '../update-reminder';
import ShareableUrlModal from '../shareable-url-modal';

import './wrapper.scss';

/**
 * Main app container. Handles showing/hiding the sidebar nav, and theme classes.
 */
export const Wrapper = ({ dataSource, displayGlobalNavigation, theme }) => {
  const [isOutdated, setIsOutdated] = useState(false);
  const [latestVersion, setLatestVersion] = useState(null);
  const [version, setVersion] = useState(null);

  useEffect(() => {
    // Skip when there's no backend to answer it, e.g. embedded with data
    // supplied directly.
    if (!isBackendAvailable(dataSource)) {
      return;
    }

    async function checkKedroVizVersion() {
      try {
        const request = await getVersion();
        const response = await request.json();

        if (request.ok) {
          setIsOutdated(response.is_outdated);
          setLatestVersion(response.latest);
          setVersion(response);
        }
      } catch (error) {
        console.error('Error fetching Kedro-Viz version:', error);
      }
    }

    checkKedroVizVersion();
  }, [dataSource]);

  const allKedroVizRoutes = (
    <Switch>
      <Route exact path={sanitizedPathname()}>
        <FlowChartWrapper />
        <FeatureHints />
      </Route>
      <Route path={`${sanitizedPathname()}workflow`}>
        <WorkflowWrapper />
      </Route>
    </Switch>
  );

  return (
    <div
      className={classnames('kedro-pipeline kedro', {
        'kui-theme--dark': theme === 'dark',
        'kui-theme--light': theme === 'light',
      })}
    >
      <h1 className="pipeline-title">Kedro-Viz</h1>
      {displayGlobalNavigation ? (
        <Router>
          <GlobalToolbar isOutdated={isOutdated} />
          <SettingsModal
            isOutdated={isOutdated}
            latestVersion={latestVersion}
          />
          {isRunningLocally() ? <ShareableUrlModal /> : null}
          {version && (
            <UpdateReminder isOutdated={isOutdated} version={version} />
          )}
          {allKedroVizRoutes}
        </Router>
      ) : (
        <MemoryRouter
          initialEntries={[window.location.pathname + window.location.search]}
        >
          {allKedroVizRoutes}
        </MemoryRouter>
      )}
    </div>
  );
};

export const mapStateToProps = (state) => ({
  dataSource: state.dataSource,
  displayGlobalNavigation: state.display.globalNavigation,
  theme: state.theme,
});

export default connect(mapStateToProps, null)(Wrapper);
